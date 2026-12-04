"""The drive's own settings out of its declarations, and the two verbs (TASKS R265).

The reply below is the BDR-209D's own MODE SENSE (10) answer under the
``current`` page control, as filed in its ``-j`` records (the same bytes
``tests/test_drive_speed.py`` pins for the read-speed cap): 14x and 40x differ
only in page 2Ah's speeds.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus import drive_declared_compare as ddc
from platterpus import drive_declared_pages as ddp
from platterpus.uiscript.report import Outcome

_PREFIX = (
    "00B2000000000000010A00030000000000000000053260C7081000000000000000200096"
    "000000000000000000000000000000000000000000000000000000000000000000000000"
    "080A040000000000000000000E0E04000000004B01FF02FF000000001A0A0003000000C8"
    "000012C01D0A000000000078151800032A363F17F1632B23"
)
_SUFFIX = (
    "00001B901B900001000000001B90000600001B900000160D0000108A00000B07000006E4000002C2"
)
REPLY_14X: str = _PREFIX + "09A501000FA009A5" + _SUFFIX
REPLY_40X: str = _PREFIX + "1B9001000FA01B90" + _SUFFIX

#: INQUIRY: peripheral 05h (CD/DVD), then vendor, product and revision, padded.
INQUIRY: str = (
    "0580053200000000" + b"PIONEER ".hex() + b"BD-RW   BDR-209D".hex() + b"1.51".hex()
)

#: GET CONFIGURATION: a header saying 16 bytes follow, then two features:
#: 0000h (profile list, current) and 001Eh (CD Read, not current), each 4 + 4.
CONFIG: str = "00000014" + "00000008" + "0000030400080000" + "001E080400000000"


def _record(reply: str = REPLY_14X, **declared: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "inquiry": {"answered": True, "bytes": INQUIRY},
        "configuration": {"answered": True, "bytes": CONFIG},
        "mode_sense_all_pages": [
            {"page_control": "current", "answered": True, "bytes": reply},
            {"page_control": "saved", "answered": False, "bytes": None},
        ],
    }
    body.update(declared)
    return {"drive_declared": body}


# --- Decoding ----------------------------------------------------------------


def test_the_bdr209d_reply_decodes_to_its_own_settings() -> None:
    pages = ddp.mode_pages(bytes.fromhex(REPLY_14X))
    assert sorted(ddc.page_name(k) for k in pages) == [
        "01h",
        "05h",
        "08h",
        "0Eh",
        "1Ah",
        "1Dh",
        "2Ah",
    ]
    found = ddp.settings_from_pages(pages)
    # The drive retries a bad read three times itself, keeps its read cache on,
    # and goes idle after 20 s and to standby after 8 minutes.
    assert found.read_retry_count == 3
    assert found.read_cache_disabled is False
    assert (found.idle_enabled, found.idle_timer_100ms) == (True, 200)
    assert (found.standby_enabled, found.standby_timer_100ms) == (True, 4800)
    assert (found.lock_supported, found.lock_state) == (True, True)
    assert (found.max_read_kbs, found.current_read_kbs) == (2469, 2469)
    # No page 0Dh in this reply: the spin-down multiplier is not read, never 0.
    assert found.inactivity_multiplier is None
    assert "spin-down after not read" in found.describe()
    assert "standby timer 480 s (enabled: yes)" in found.describe()


def test_identity_and_features_are_read_from_their_replies() -> None:
    snap = ddc.snapshot_from_record(_record())
    assert snap.state == ddp.READ
    assert snap.identity == ddp.Identity("PIONEER", "BD-RW   BDR-209D", "1.51")
    assert snap.features == (ddp.Feature(0x0000, True), ddp.Feature(0x001E, False))
    assert "firmware 1.51" in snap.describe()
    # The saved page control was not answered: it is absent, not empty.
    assert set(snap.pages) == {"current"}


def test_page_0d_gives_the_spin_down_multiplier() -> None:
    # Header (length 0x0E, no block descriptors), then page 0Dh with byte 3 = 0Bh.
    reply = bytes.fromhex("000E000000000000" + "0D06000B003C004B")
    found = ddp.settings_from_pages(ddp.mode_pages(reply))
    assert found.inactivity_multiplier == 0x0B
    assert "spin-down after 2 min" in found.describe()


def test_a_subpage_never_shadows_its_page() -> None:
    reply = bytes.fromhex("0016000000000000" + "0A0200FF" + "4A01000400000000" + "0000")
    pages = ddp.mode_pages(reply)
    assert 0x0A in pages and (0x0A << 8 | 0x01) in pages
    assert ddc.page_name(0x0A << 8 | 0x01) == "0Ah/01h"


def test_a_record_without_declarations_says_why_never_no() -> None:
    assert "no drive_declared" in ddc.snapshot_from_record({}).state
    assert "null" in ddc.snapshot_from_record({"drive_declared": None}).state
    assert ddc.snapshot_from_record([]).state != ddp.READ
    assert "not read" in ddp.DriveSettings().describe()


# --- Comparing ----------------------------------------------------------------


def test_the_speed_change_is_named_by_page_and_byte() -> None:
    before = ddc.snapshot_from_record(_record(REPLY_14X))
    after = ddc.snapshot_from_record(_record(REPLY_40X))
    lines = ddc.differences(before, after)
    assert len(lines) == 1
    assert lines[0].startswith("page 2Ah (current) changed at byte(s) 8, 9, 14, 15")


def test_the_same_declarations_are_no_change() -> None:
    snap = ddc.snapshot_from_record(_record())
    assert ddc.differences(snap, snap) == []


def test_a_firmware_revision_and_a_feature_change_are_named() -> None:
    other = INQUIRY[:-8] + b"1.52".hex()
    config = CONFIG[:-16] + "001E090400000000"
    before = ddc.snapshot_from_record(_record())
    after = ddc.snapshot_from_record(
        _record(
            inquiry={"answered": True, "bytes": other},
            configuration={"answered": True, "bytes": config},
        )
    )
    lines = ddc.differences(before, after)
    assert any("firmware 1.51" in line and "firmware 1.52" in line for line in lines)
    assert "feature(s) whose current bit changed: 001Eh" in lines


def test_what_only_one_reading_read_is_not_called_a_change() -> None:
    before = ddc.snapshot_from_record(_record())
    after = ddc.snapshot_from_record(_record(inquiry={"answered": False}))
    assert not any("identity" in line for line in ddc.differences(before, after))


# --- Never raises (a parser of external output) ------------------------------


@settings(max_examples=300, deadline=None)
@given(st.binary(max_size=600))
def test_decoding_any_bytes_never_raises(data: bytes) -> None:
    ddp.settings_from_pages(ddp.mode_pages(data))
    ddp.features(data)
    ddp.inquiry_identity(data)


_JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=40),
    lambda inner: (
        st.lists(inner, max_size=4)
        | st.dictionaries(st.text(max_size=20), inner, max_size=4)
    ),
    max_leaves=20,
)


@settings(max_examples=300, deadline=None)
@given(_JSON, st.sampled_from(["", "00", REPLY_14X[:40], CONFIG, "zz"]))
def test_reading_any_record_never_raises(value: object, hexed: str) -> None:
    for record in (
        value,
        {"drive_declared": value},
        {
            "drive_declared": {
                "inquiry": {"answered": True, "bytes": hexed},
                "configuration": {"answered": True, "bytes": hexed},
                "mode_sense_all_pages": [
                    {"page_control": "current", "answered": True, "bytes": hexed},
                    value,
                ],
            }
        },
    ):
        snap = ddc.snapshot_from_record(record)
        snap.describe()
        ddc.differences(snap, snap)


# --- The verbs ------------------------------------------------------------------


class _Runner:
    """Just enough of `ScriptRunner` for the mixin."""

    def __init__(self, rips: Path, argv: list[str]) -> None:
        from platterpus.uiscript.drive_declared_verbs import DriveDeclaredVerbsMixin

        self.mixin = type("R", (DriveDeclaredVerbsMixin,), {})()
        self.mixin._window = SimpleNamespace()
        self.mixin._last_cyanrip_argv = argv
        self.mixin._declared_snapshots = {}
        self.records: list[tuple[Any, str]] = []
        self.mixin._record = lambda step, outcome, detail="", **_k: self.records.append(
            (outcome, detail)
        )
        self.mixin._rips_folder = lambda: (rips, "")


def _step(verb: str, *args: str) -> Any:
    return SimpleNamespace(verb=verb, args=list(args), line_no=7, source=verb)


def _write(folder: Path, name: str, reply: str) -> list[str]:
    (folder / name).write_text(json.dumps(_record(reply)), encoding="utf-8")
    return ["cyanrip", "-N", "-I", "--diagnostics", name]


def test_record_then_compare_names_what_moved(tmp_path: Path) -> None:
    run = _Runner(tmp_path, _write(tmp_path, "a.json", REPLY_14X))
    run.mixin._do_record_drive_declared(_step("record-drive-declared", "start"))
    assert run.records[-1][0] is Outcome.INFO
    assert "firmware 1.51" in run.records[-1][1]
    run.mixin._last_cyanrip_argv = _write(tmp_path, "b.json", REPLY_40X)
    run.mixin._do_record_drive_declared(_step("record-drive-declared", "end"))
    run.mixin._do_compare_drive_declared(
        _step("compare-drive-declared", "start", "end")
    )
    outcome, detail = run.records[-1]
    assert outcome is Outcome.INFO and "page 2Ah (current) changed" in detail


def test_compare_has_a_floor_a_label_not_read_fails(tmp_path: Path) -> None:
    run = _Runner(tmp_path, ["cyanrip", "-N", "-I"])
    run.mixin._do_record_drive_declared(_step("record-drive-declared", "start"))
    assert "sent no --diagnostics" in run.records[-1][1]
    assert run.records[-1][0] is Outcome.INFO
    run.mixin._do_compare_drive_declared(
        _step("compare-drive-declared", "start", "end")
    )
    outcome, detail = run.records[-1]
    assert outcome is Outcome.FAIL and "no record-drive-declared end" in detail
    run.mixin._do_record_drive_declared(_step("record-drive-declared", "end"))
    run.mixin._do_compare_drive_declared(
        _step("compare-drive-declared", "start", "end")
    )
    outcome, detail = run.records[-1]
    assert outcome is Outcome.FAIL and "were not read" in detail


def test_a_missing_record_file_is_said_not_raised(tmp_path: Path) -> None:
    run = _Runner(tmp_path, ["cyanrip", "-I", "--diagnostics", "gone.json"])
    run.mixin._do_record_drive_declared(_step("record-drive-declared", "x"))
    assert "could not be read" in run.records[-1][1]


def test_first_is_the_runs_earliest_other_reading(tmp_path: Path) -> None:
    from platterpus.uiscript.drive_declared_verbs import comparison

    run = _Runner(tmp_path, _write(tmp_path, "a.json", REPLY_14X))
    run.mixin._do_record_drive_declared(_step("record-drive-declared", "start"))
    run.mixin._last_cyanrip_argv = _write(tmp_path, "b.json", REPLY_40X)
    run.mixin._do_record_drive_declared(_step("record-drive-declared", "end"))
    outcome, detail = comparison(run.mixin._declared_snapshots, "first", "end")
    assert outcome is Outcome.INFO and detail.startswith("start → end: page 2Ah")


def test_first_with_no_earlier_reading_says_so_and_does_not_fail(
    tmp_path: Path,
) -> None:
    from platterpus.uiscript.drive_declared_verbs import comparison

    run = _Runner(tmp_path, _write(tmp_path, "b.json", REPLY_40X))
    run.mixin._do_record_drive_declared(_step("record-drive-declared", "end"))
    outcome, detail = comparison(run.mixin._declared_snapshots, "first", "end")
    assert outcome is Outcome.INFO and "only reading" in detail
    # A named label that never ran is still the floor.
    outcome, _ = comparison(run.mixin._declared_snapshots, "start", "end")
    assert outcome is Outcome.FAIL
