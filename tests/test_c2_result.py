# SPDX-License-Identifier: GPL-3.0-only
"""TASKS R322: what a drive DID when asked for C2 pointers, kept in its profile.

The rows below are the shape of the owner's run of 2026-12-23 (0.7.141 with `.40`):
24 of its 30 `--read-c2` records flagged bytes and 6 flagged none, on one drive
whose capabilities page declares no C2.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_second_reader_step import _runner
from test_ui_main_window import _make_window, stop_window_threads

from platterpus import c2_result as c2
from platterpus.drive_profile_store import DriveProfileStore
from platterpus.drive_profiles import DriveProfile
from platterpus.drive_report import drive_lines
from platterpus.uiscript.script import parse

_FLAGGED_READ: dict[str, object] = {
    "lsn": 83426,
    "sectors": 25,
    "ms_since_open": 24013,
    "utc": "2026-12-23T23:02:04.630Z",
    "flagged": [10412, 10451, 10458],
    "flagged_total": 3,
}
#: A track not read with C2 pointers states every key as null (diagnostics.c, `.40`).
_NOT_ASKED: dict[str, object] = {
    "c2_reads": None,
    "c2_reads_dropped": None,
    "c2_refused_reads": None,
    "c2_refusals": None,
}


def _asked(reads: int = 0, *, refused: int = 0, dropped: int = 0) -> dict[str, object]:
    return {
        "c2_reads": [_FLAGGED_READ] * reads,
        "c2_reads_dropped": dropped,
        "c2_refused_reads": refused,
        "c2_refusals": [],
    }


def _record(*rows: dict[str, object]) -> dict[str, object]:
    return {
        "schema": "cyanrip-diagnostics/18",
        "cyanrip": {"version": "0.9.4-rc3+platterpus.40", "vcs": "9559c6f"},
        "finished_at": "2026-12-23T18:03:08-05:00",
        "rip": {"track_state": list(rows)},
    }


def test_a_flagged_read_is_the_answer_with_its_build_and_its_time_in_utc() -> None:
    result = c2.from_record(_record(_NOT_ASKED, _asked(2, refused=1, dropped=3)))
    assert result == c2.C2Result(
        state=c2.FLAGGED,
        tracks=1,
        flagged_reads=5,  # the two listed and the three the ripper counted past them
        refused_reads=1,
        ripper="0.9.4-rc3+platterpus.40 9559c6f",
        finished_at="2026-12-23T23:03:08+00:00",
    )


def test_nothing_flagged_and_refused_are_two_answers_and_neither_is_a_no() -> None:
    clean = c2.from_record(_record(_asked()))
    refused = c2.from_record(_record(_asked(), _asked(refused=4)))
    assert clean is not None and clean.state == c2.NOTHING_FLAGGED
    assert refused is not None and refused.state == c2.REFUSED
    assert "a clean disc and a drive without them both give" in c2.words(clean)
    assert "4 C2 read(s) did not complete" in c2.words(refused)


def test_a_rip_that_did_not_ask_leaves_no_answer() -> None:
    """Null is *not asked*. Read as an empty list it would say a drive that nobody
    asked had answered."""
    assert c2.from_record(_record(_NOT_ASKED, _NOT_ASKED)) is None
    assert c2.words(None).startswith("not asked")


def test_a_later_clean_disc_does_not_undo_a_drive_that_flagged() -> None:
    flagged = c2.C2Result(c2.FLAGGED, 1, 2, 0)
    clean = c2.C2Result(c2.NOTHING_FLAGGED, 1, 0, 0)
    refused = c2.C2Result(c2.REFUSED, 1, 0, 9)
    again = c2.C2Result(c2.FLAGGED, 1, 7, 0)
    assert c2.keep(flagged, clean) is flagged and c2.keep(flagged, refused) is flagged
    assert c2.keep(flagged, again) is again
    assert c2.keep(None, clean) is clean and c2.keep(clean, refused) is refused
    assert c2.keep(refused, flagged) is flagged


_json = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=20),
    lambda x: st.lists(x, max_size=4) | st.dictionaries(st.text(max_size=8), x),
    max_leaves=12,
)


@given(value=_json)
def test_the_readers_never_raise(value: object) -> None:
    c2.from_record(value)
    c2.from_record({"rip": {"track_state": [value]}, "cyanrip": value})
    c2.from_record({"rip": {"track_state": [{"c2_reads": value}]}})
    c2.from_record({**_record(_asked(1)), "finished_at": value, "cyanrip": value})
    c2.from_dict(value)
    c2.from_dict({"state": value, "tracks": value})


def test_the_answer_survives_the_profile_file_and_a_bad_one_is_dropped(
    tmp_path: Path,
) -> None:
    path = tmp_path / "drive_profiles.json"
    result = c2.C2Result(c2.FLAGGED, 1, 2, 0, "b", "2026-12-23T23:03:08+00:00")
    store = DriveProfileStore(path=path)
    store.upsert(DriveProfile("fp", "ACME", "CD", c2_result=result))
    store.save()
    loaded = DriveProfileStore.load(path).get("fp")
    assert loaded is not None and loaded.c2_result == result

    noisy = c2.from_record(
        {**_record(_asked(1)), "cyanrip": {"version": "\x1f" * 60, "vcs": "c" * 99}}
    )
    assert noisy is not None and noisy.ripper
    assert c2.from_dict(c2.to_dict(noisy)) == noisy, "it loses its end on each read"

    saved = c2.to_dict(result)
    assert saved is not None
    for bad in (
        {**saved, "state": "yes"},
        {**saved, "flagged_reads": -1},
        {**saved, "tracks": True},
        {**saved, "refused_reads": None},
    ):
        assert c2.from_dict(bad) is None, bad


def test_the_drive_report_says_what_the_drive_did_beside_what_it_declares() -> None:
    profile = DriveProfile("fp", "ACME", "CD")
    line = next(x for x in drive_lines(profile) if "C2 pointers when asked" in x)
    assert "not asked" in line
    asked = replace(profile, c2_result=c2.from_record(_record(_asked(2))))
    line = next(x for x in drive_lines(asked) if "C2 pointers when asked" in x)
    assert "returns them: 2 read(s) flagged bytes" in line
    assert "2026-12-23T23:03:08+00:00" in line


def test_only_a_command_that_asked_and_wrote_its_own_record_is_read(
    tmp_path: Path,
) -> None:
    record = tmp_path / "cyanrip-diagnostics-x.json"
    record.write_text(json.dumps(_record(_asked(1))), encoding="utf-8")
    argv = ["cyanrip", "-N", "--diagnostics", record.name, "--read-c2"]
    now = time.time()
    assert c2.of_step(argv, tmp_path, now) is not None
    assert c2.of_step(argv[:-1], tmp_path, now) is None, "it did not ask"
    os.utime(record, (now - 60, now - 60))
    assert c2.of_step(argv, tmp_path, now) is None, "an earlier run's record"
    record.unlink()
    assert c2.of_step(argv, tmp_path, now) is None


def test_a_drive_test_that_asks_teaches_the_window_and_an_ordinary_one_does_not(
    qapp: object, tmp_path: Path, monkeypatch: Any
) -> None:
    def fake(
        _tool: str, _binary: str, args: list[str], **_kw: object
    ) -> tuple[int, str]:
        name = args[args.index("--diagnostics") + 1]
        row = _asked(2) if "--read-c2" in args else _NOT_ASKED
        (tmp_path / name).write_text(json.dumps(_record(row)), encoding="utf-8")
        return 0, "ok"

    monkeypatch.setattr("platterpus.adapters.rip_backend.run_capture", fake)
    learned: list[tuple[str, c2.C2Result]] = []
    runner = _runner(tmp_path, reading=False)
    runner._window._learn_c2_result = lambda d, r: learned.append((d, r))
    for extra in ("", " --read-c2"):
        line = f"cyanrip -N -d /dev/sr0 -l 5 -D x --diagnostics r.json{extra}"
        runner._execute(parse(line)[0])
        end = time.monotonic() + 5.0
        while runner._pending_cyanrip is not None and time.monotonic() < end:
            runner._service_cyanrip()
            time.sleep(0.01)
        assert runner._pending_cyanrip is None
        assert len(learned) == (1 if extra else 0)
    assert learned[0][0] == "/dev/sr0" and learned[0][1].state == c2.FLAGGED


@pytest.fixture()
def make_window(qapp: Any) -> Iterator[Callable[[], Any]]:
    """Windows made by the test, their threads joined before the next test."""
    made: list[Any] = []

    def factory() -> Any:
        made.append(_make_window(qapp))
        return made[-1]

    yield factory
    for window in made:
        stop_window_threads(window)
        window.deleteLater()


@pytest.mark.parametrize(
    ("device", "listed", "kept"),
    [
        ("/dev/sr0", ("/dev/sr0", "/dev/sr1"), True),
        ("", ("/dev/sr0",), True),
        ("", ("/dev/sr0", "/dev/sr1"), False),  # cyanrip chose; we do not know which
        ("/dev/sr7", ("/dev/sr0",), False),
    ],
)
def test_the_window_keeps_the_answer_only_for_a_drive_it_is_sure_of(
    make_window: Callable[[], Any],
    monkeypatch: pytest.MonkeyPatch,
    device: str,
    listed: tuple[str, ...],
    kept: bool,
) -> None:
    from platterpus.parsers.drive_list import DriveDescriptor

    window = make_window()
    drives = [DriveDescriptor(d, "ACME", f"CD {d[-1]}", "1") for d in listed]
    monkeypatch.setattr(window._drive_picker, "all_drives", lambda: drives)
    monkeypatch.setattr(
        type(window), "_fingerprint_for", lambda _s, d: (d.device, "", "")
    )
    for d in listed:
        window._drive_profiles.upsert(DriveProfile(d, "ACME", "CD"))
    window._learn_c2_result(device, c2.C2Result(c2.FLAGGED, 1, 2, 0))
    found = {
        d: profile.c2_result is not None
        for d in listed
        if (profile := window._drive_profiles.get(d)) is not None
    }
    assert found == {d: kept and d == listed[0] for d in listed}
