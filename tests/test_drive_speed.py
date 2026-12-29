"""The drive's own read cap: read, compared, and kept between runs (TASKS R255).

The two MODE SENSE replies below are the drive's own, from the owner's filed
runs: the BDR-209D's ``current`` page control on 2026-12-01 (reference disc,
14x) and on 2026-11-30 (damaged disc, 40x). They differ in page 2Ah's two read
speeds and nothing else, which is the measurement this test pins.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus import drive_speed_compare as dsc
from platterpus import drive_speed_state as dss

_PREFIX = (
    "00B2000000000000010A00030000000000000000053260C7081000000000000000200096"
    "000000000000000000000000000000000000000000000000000000000000000000000000"
    "080A040000000000000000000E0E04000000004B01FF02FF000000001A0A0003000000C8"
    "000012C01D0A000000000078151800032A363F17F1632B23"
)
_SUFFIX = (
    "00001B901B900001000000001B90000600001B900000160D0000108A00000B07000006E4000002C2"
)
#: Page 2Ah's max read speed, 01 00 (volume levels), 0F A0 (buffer), current read.
REPLY_14X: str = _PREFIX + "09A501000FA009A5" + _SUFFIX
REPLY_40X: str = _PREFIX + "1B9001000FA01B90" + _SUFFIX


def _record(reply: str, start_kb: int, end_kb: int, **extra: Any) -> dict[str, Any]:
    return {
        "started_at": extra.pop("started_at", "2026-12-01T04:28:39-05:00"),
        "invocation": extra.pop("invocation", ["cyanrip", "-N", "-I"]),
        "drive_declared": {
            "mode_sense_all_pages": [
                {"page_control": "current", "answered": True, "bytes": reply},
                {"page_control": "changeable", "answered": True, "bytes": "00"},
            ],
            "read_performance": {
                "answered": True,
                "descriptors": [
                    {
                        "start_lba": 0,
                        "start_kb_per_s": start_kb,
                        "end_lba": 268706,
                        "end_kb_per_s": end_kb,
                    }
                ],
            },
            "vendor_settings": extra.pop(
                "vendor", {"requested": False, "answered": None}
            ),
        },
    }


# --- Reading what the drive declares ----------------------------------------


def test_the_14x_reply_reads_as_a_14x_cap() -> None:
    cap = dss.cap_from_record(_record(REPLY_14X, 1012, 2469))
    assert cap.max_read_kb == 2469 and cap.current_read_kb == 2469
    assert cap.cap_x() == 14.0
    assert "page 2Ah max 14.0x" in cap.describe()
    assert "GET PERFORMANCE 5.7x to 14.0x" in cap.describe()


def test_the_most_and_the_present_speed_are_not_mixed_up() -> None:
    """Both filed replies carry one speed twice, so a swap of the two passed here."""
    cap = dss.cap_from_record(
        _record(_PREFIX + "1B9001000FA009A5" + _SUFFIX, 1012, 2469)
    )
    assert (cap.max_read_kb, cap.current_read_kb) == (7056, 2469)


def test_the_40x_reply_reads_as_a_40x_cap() -> None:
    cap = dss.cap_from_record(_record(REPLY_40X, 2894, 7056))
    assert cap.cap_x() == 40.0
    assert cap.performance_start_kb == 2894


def test_get_performance_alone_still_gives_a_cap() -> None:
    record = _record("00", 1012, 2469)
    assert dss.cap_from_record(record).cap_x() == 14.0


def test_a_record_with_no_declarations_says_not_read() -> None:
    cap = dss.cap_from_record({"started_at": "x"})
    assert cap.cap_x() is None
    assert cap.describe().startswith("cap not read")


def test_the_pioneer_reply_is_kept_when_it_was_asked_for() -> None:
    vendor = {
        "requested": True,
        "answered": True,
        "bytes": "0011",
        "pureread": {"mode": "standard"},
    }
    cap = dss.cap_from_record(_record(REPLY_14X, 1012, 2469, vendor=vendor))
    assert cap.vendor_answered is True and cap.vendor_pureread == "standard"
    assert "PureRead standard" in cap.describe()


@settings(max_examples=200, deadline=None)
@given(
    st.recursive(
        st.none() | st.booleans() | st.integers() | st.text(),
        lambda c: st.lists(c) | st.dictionaries(st.text(), c),
        max_leaves=30,
    )
)
def test_reading_a_record_never_raises(value: object) -> None:
    dss.cap_from_record(value)
    dss.cap_from_record({"drive_declared": value})
    dss.cap_from_record(
        {
            "drive_declared": {
                "mode_sense_all_pages": value,
                "read_performance": value,
                "vendor_settings": value,
            }
        }
    )


@settings(max_examples=200, deadline=None)
@given(st.text())
def test_reading_a_reply_or_a_history_line_never_raises(text: str) -> None:
    dss._capabilities_page(text)
    dsc.probe_from_json(text)


def test_a_record_file_is_read_with_its_time_and_command(tmp_path: Path) -> None:
    path = tmp_path / "cyanrip-diagnostics-20261201T092839Z.json"
    path.write_text(json.dumps(_record(REPLY_14X, 1012, 2469)), encoding="utf-8")
    record = dss.record_cap(path)
    assert record is not None
    assert record.started_at == "2026-12-01T04:28:39-05:00"
    assert record.invocation == "cyanrip -N -I" and record.cap.cap_x() == 14.0
    assert dss.record_cap(tmp_path / "missing.json") is None


# --- The host: the SATA link and the boot -------------------------------------


def _fake_sys(root: Path) -> None:
    dev = (
        root
        / "devices"
        / "pci0000:00"
        / "ata2"
        / "host1"
        / "target1:0:0"
        / "1:0:0:0"
        / "block"
        / "sr0"
    )
    dev.mkdir(parents=True)
    (root / "block").mkdir()
    (root / "block" / "sr0").symlink_to(dev)
    link = root / "class" / "ata_link" / "link2"
    link.mkdir(parents=True)
    (link / "sata_spd").write_text("1.5 Gbps\n")
    device = root / "class" / "ata_device" / "dev2.0"
    device.mkdir(parents=True)
    (device / "xfer_mode").write_text("XFER_UDMA_5\n")
    (device / "spdn_cnt").write_text("0\n")


def test_the_link_is_read_through_the_ata_port_that_holds_the_drive(
    tmp_path: Path,
) -> None:
    _fake_sys(tmp_path)
    link = dss.link_state("/dev/sr0", tmp_path)
    assert link == dss.LinkState("ata2", "1.5 Gbps", "XFER_UDMA_5", "0")
    assert "speed-downs 0" in link.describe()


def test_a_drive_not_on_an_ata_port_says_not_read(tmp_path: Path) -> None:
    assert dss.link_state("/dev/sr9", tmp_path) == dss.LinkState()
    assert dss.link_state("", tmp_path).describe() == "SATA link not read"


def test_the_boot_id_is_read_from_proc(tmp_path: Path) -> None:
    random = tmp_path / "sys" / "kernel" / "random"
    random.mkdir(parents=True)
    (random / "boot_id").write_text("1234-abcd\n")
    assert dss.boot_id(tmp_path) == "1234-abcd"
    assert dss.boot_id(tmp_path / "none") is None


# --- Where it changed ---------------------------------------------------------


def _cap(x: float) -> dss.SpeedCap:
    kb = round(x * dss.ONE_X_KB_PER_S)
    return dss.SpeedCap(max_read_kb=kb, current_read_kb=kb)


def _probe(
    label: str,
    at: str,
    x: float | None,
    boot: str = "b1",
    disc: str = "d1",
    spdn: str = "0",
) -> dsc.Probe:
    return dsc.Probe(
        label,
        at,
        10,
        boot,
        disc,
        _cap(x) if x else dss.SpeedCap(),
        dss.LinkState("ata2", "1.5 Gbps", "XFER_UDMA_5", spdn),
    )


def _rip(at: str, x: float, name: str = "rip") -> dss.RecordCap:
    return dss.RecordCap(at, name, "cyanrip -N", _cap(x))


def test_a_change_within_the_run_names_what_lay_either_side() -> None:
    probes = [_probe("start", "2026-12-01T09:00:00+00:00", 40.0)]
    records = [
        _rip("2026-12-01T04:10:00-05:00", 40.0, "first"),  # 09:10 UTC, by its offset
        _rip("2026-12-01T09:20:00+00:00", 14.0, "second"),
    ]
    found = dsc.classify(probes, records, None)
    change = [f for f in found if f.startswith("CHANGED WITHIN THE RUN")]
    assert len(change) == 1, found
    assert "rip record first" in change[0] and "rip record second" in change[0]


def test_records_are_ordered_by_the_moment_not_by_the_text() -> None:
    """A record stamped -05:00 sorts by its UTC moment; text order would put a
    04:10-05:00 record (09:10 UTC) before a 09:05Z probe and invent a change."""
    probes = [_probe("start", "2026-12-01T09:05:00+00:00", 14.0)]
    records = [_rip("2026-12-01T04:10:00-05:00", 14.0)]
    found = dsc.classify(probes, records, None)
    assert "the cap did not change within the run" in found


def test_a_change_between_runs_across_a_restart_says_so() -> None:
    previous = _probe("end", "2026-11-30T05:20:00+00:00", 40.0, boot="b1")
    first = _probe("start", "2026-12-01T09:28:00+00:00", 14.0, boot="b2")
    found = dsc.classify([first], [], previous)
    assert any("CHANGED BETWEEN RUNS" in f and "restarted" in f for f in found), found


def test_a_change_between_runs_with_nothing_seen_points_at_the_drive() -> None:
    previous = _probe("end", "2026-11-30T05:20:00+00:00", 40.0)
    first = _probe("start", "2026-12-01T09:28:00+00:00", 14.0)
    found = dsc.classify([first], [], previous)
    assert any("the drive itself" in f for f in found), found


def test_a_disc_change_and_a_link_step_down_are_both_named() -> None:
    previous = _probe("end", "2026-11-30T05:20:00+00:00", 40.0, disc="d1", spdn="0")
    first = _probe("start", "2026-12-01T09:28:00+00:00", 14.0, disc="d2", spdn="3")
    found = " ".join(dsc.classify([first], [], previous))
    assert "the disc changed" in found and "speed-down count went 0 to 3" in found


def test_the_same_cap_as_the_last_run_ended_with_is_no_change() -> None:
    previous = _probe("end", "2026-11-30T05:20:00+00:00", 14.0)
    first = _probe("start", "2026-12-01T09:28:00+00:00", 14.0)
    assert any(
        "no change between runs" in f for f in dsc.classify([first], [], previous)
    )


def test_a_run_that_read_no_cap_says_so() -> None:
    assert dsc.classify(
        [_probe("start", "2026-12-01T09:00:00+00:00", None)], [], None
    ) == ["no probe or rip record in this run carried the drive's read-speed cap"]


# --- The history --------------------------------------------------------------


def test_the_history_round_trips_and_keeps_the_newest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "data" / dsc.HISTORY_FILE_NAME
    monkeypatch.setattr(dsc, "HISTORY_LIMIT", 3)
    for n in range(5):
        assert (
            dsc.append_history(
                path, [_probe(f"p{n}", f"2026-12-0{n + 1}T00:00:00+00:00", 14.0)]
            )
            == ""
        )
    kept = dsc.load_history(path)
    assert [p.label for p in kept] == ["p2", "p3", "p4"]
    assert kept[-1].cap.cap_x() == 14.0 and kept[-1].link.port == "ata2"


def test_an_unwritable_history_says_why_and_never_raises(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("not a folder")
    problem = dsc.append_history(blocker / "history.jsonl", [_probe("p", "t", 14.0)])
    assert "could not be written" in problem


# --- The verbs ------------------------------------------------------------------


class _Runner:
    """Just enough of `ScriptRunner` for the mixin: a window, argv, a recorder."""

    def __init__(
        self, rips: Path, argv: list[str], started: str = "2026-12-01T09:00:00+00:00"
    ) -> None:
        from platterpus.uiscript.drive_speed_verbs import DriveSpeedVerbsMixin

        self.mixin = type("R", (DriveSpeedVerbsMixin,), {})()
        self.mixin._window = SimpleNamespace(_current_disc_id="disc-1")  # type: ignore[assignment]
        self.mixin._report = SimpleNamespace(started_at=started)  # type: ignore[assignment]
        self.mixin._last_cyanrip_argv = argv
        self.mixin._drive_speed_probes = []
        self.records: list[tuple[Any, str]] = []
        self.mixin._record = lambda step, outcome, detail="", **_k: self.records.append(
            (outcome, detail)
        )  # type: ignore[method-assign]
        self.mixin._rips_folder = lambda: (rips, "")  # type: ignore[method-assign]


def _step(verb: str, *args: str) -> Any:
    return SimpleNamespace(
        verb=verb, args=list(args), line_no=42, source=f"{verb} {' '.join(args)}"
    )


def test_record_drive_speed_reads_the_record_the_probe_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from platterpus.uiscript import drive_speed_verbs
    from platterpus.uiscript.report import Outcome

    monkeypatch.setattr(drive_speed_verbs, "history_path", lambda: tmp_path / "h.jsonl")
    name = "cyanrip-diagnostics-20261201T092839Z.json"
    (tmp_path / name).write_text(
        json.dumps(_record(REPLY_14X, 1012, 2469)), encoding="utf-8"
    )
    run = _Runner(tmp_path, ["cyanrip", "-N", "-I", "--diagnostics", name])
    run.mixin._do_record_drive_speed(_step("record-drive-speed", "start"))
    outcome, detail = run.records[-1]
    assert outcome is Outcome.INFO and "cap 14.0x" in detail and "disc disc-1" in detail
    assert run.mixin._drive_speed_probes[0].source == name
    # TASKS R315: the probe names the run that took it, so the history's chart
    # can read it run by run, and the run survives the history's round trip.
    probe = run.mixin._drive_speed_probes[0]
    assert probe.run == "2026-12-01T09:00:00+00:00"
    assert dsc.probe_from_json(dsc.probe_to_json(probe)) == probe


def test_record_drive_speed_without_a_record_says_why(tmp_path: Path) -> None:
    run = _Runner(tmp_path, ["cyanrip", "-N", "-I"])
    run.mixin._do_record_drive_speed(_step("record-drive-speed", "start"))
    assert "sent no --diagnostics" in run.records[-1][1]
    assert "cap not read" in run.records[-1][1]


def test_compare_reads_the_runs_records_writes_the_history_and_has_a_floor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from platterpus.uiscript import drive_speed_verbs
    from platterpus.uiscript.report import Outcome

    history = tmp_path / "h.jsonl"
    monkeypatch.setattr(drive_speed_verbs, "history_path", lambda: history)
    run = _Runner(tmp_path, [])
    run.mixin._do_compare_drive_speed(_step("compare-drive-speed"))
    assert run.records[-1][0] is Outcome.FAIL, (
        "a run that read no cap passed by finding nothing"
    )

    old = _record(REPLY_40X, 2894, 7056, started_at="2026-11-30T04:00:00-05:00")
    (tmp_path / "cyanrip-diagnostics-20261130T090000Z.json").write_text(json.dumps(old))
    for n in (1, 2):
        rec = _record(
            REPLY_14X, 1012, 2469, started_at=f"2026-12-01T0{4 + n}:00:00-05:00"
        )
        (tmp_path / f"cyanrip-diagnostics-20261201T0{9 + n}0000Z.json").write_text(
            json.dumps(rec)
        )
    run.mixin._drive_speed_probes = [_probe("end", "2026-12-01T11:00:00+00:00", 14.0)]
    run.mixin._do_compare_drive_speed(_step("compare-drive-speed"))
    outcome, detail = run.records[-1]
    assert outcome is Outcome.INFO, detail
    assert "3 time(s): 14.0x" in detail, "the 2026-11-30 record is not this run's"
    assert [p.label for p in dsc.load_history(history)] == ["end"]


def test_comparing_twice_in_one_run_saves_each_probe_once_against_the_run_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TASKS R260: a Full run compares the cap in U2, Read-speed cap, Drive speed,
    the damaged disc and every census disc. Each comparison saved every probe of
    the run so far, so the history held them over and over, and from the second
    comparison on "since the last run" was this run's own earlier probe."""
    from platterpus.uiscript import drive_speed_verbs

    history = tmp_path / "h.jsonl"
    monkeypatch.setattr(drive_speed_verbs, "history_path", lambda: history)
    dsc.append_history(history, [_probe("lastrun", "2026-11-30T09:00:00+00:00", 40.0)])
    run = _Runner(tmp_path, [])
    run.mixin._drive_speed_probes = [
        _probe("start", "2026-12-01T09:00:00+00:00", 14.0),
        _probe("end", "2026-12-01T10:00:00+00:00", 14.0),
    ]
    run.mixin._do_compare_drive_speed(_step("compare-drive-speed"))
    first = run.records[-1][1]
    run.mixin._drive_speed_probes.append(
        _probe("census1", "2026-12-01T11:00:00+00:00", 14.0)
    )
    run.mixin._do_compare_drive_speed(_step("compare-drive-speed"))
    second = run.records[-1][1]
    assert [p.label for p in dsc.load_history(history)] == [
        "lastrun",
        "start",
        "end",
        "census1",
    ], "each probe is saved once"
    # Both comparisons set this run beside the run before it, 40x, not beside
    # this run's own `end`.
    assert "40" in first and "40" in second, (first, second)
