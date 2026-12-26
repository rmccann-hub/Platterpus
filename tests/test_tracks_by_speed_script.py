# SPDX-License-Identifier: GPL-3.0-only
"""`docs/rig-scripts/tracksbyspeed.py`, the short test the owner runs on the drive (TASKS R441).

It is the one file of ours that changes a drive setting, allowed for this test alone
(the owner, 2026-12-26), so what it may send is held here byte for byte. The rest
runs the whole script against a drive and a ripper that are stand-ins: the drive
answers the listed commands and drops to 14x or 40x by the mode in force at the
load, as the owner's own test measured, and the ripper writes a record in the
fork's shape. No stand-in can say what the real drive reads; the owner's run does.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import signal
import subprocess
import sys
import tarfile
import time
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

from platterpus.adapters.cyanrip_backend import assert_metadata_lookup_disabled

_SCRIPT = Path(__file__).resolve().parents[1] / "docs/rig-scripts/tracksbyspeed.py"


@pytest.fixture
def script() -> Iterator[ModuleType]:
    """The script, loaded as a module, with the process's signal handlers put back after."""
    spec = importlib.util.spec_from_file_location("tracksbyspeed", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["tracksbyspeed"] = module
    held = {
        s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
    }
    try:
        spec.loader.exec_module(module)
        yield module
    finally:
        for sig, handler in held.items():
            signal.signal(sig, handler)
        del sys.modules["tracksbyspeed"]


def _speed_page(cap: int) -> bytes:
    """A MODE SENSE reply holding page 2Ah alone, declaring this top speed."""
    page = bytearray(66)
    page[0], page[1] = 0x2A, 64
    page[8:10] = round(cap * 176.4).to_bytes(2, "big")
    return bytes(8) + bytes(page)


class _FakeDrive:
    """The BDR-209D as the owner's test found it, for the listed commands only."""

    def __init__(self, module: ModuleType, *, lead_out: int = 268_707) -> None:
        self.module = module
        self.lead_out = lead_out
        self.mode = 2
        self.cap = 14
        self.open = False
        self.locked = True
        self.sent: list[bytes] = []
        self.refuse_restore = False

    def answer(self, command: bytes) -> object:
        m = self.module
        self.sent.append(command)
        if command == m.INQUIRY:
            return m.Reply(bytes(8) + b"PIONEER BD-RW   BDR-209D1.51" + bytes(20))
        if command == m.READ_TOC:
            rows = [*((n, n * 1000) for n in range(1, 15)), (0xAA, self.lead_out)]
            body = b"".join(
                bytes([0, 0, n, 0]) + at.to_bytes(4, "big") for n, at in rows
            )
            return m.Reply((len(body) + 2).to_bytes(2, "big") + b"\x01\x0e" + body)
        if command == m.SETTINGS_PAGE:
            return m.Reply(bytes([0xFF, 0xFF, self.mode, 2]) + bytes(252))
        if command == m.SPEED_PAGE:
            return m.Reply(_speed_page(self.cap))
        if command == m.UNLOCK_TRAY:
            self.locked = False
        elif command == m.OPEN_TRAY:
            if self.locked:
                return m.Reply(status=2, sense=bytes([0x70, 0, 5, *bytes(9), 0x53, 2]))
            self.open = True
        elif command == m.CLOSE_TRAY:
            self.open, self.locked = False, True
            self.cap = 40 if self.mode in (2, 3) else 14
        elif command[0] == 0xBB:
            if self.refuse_restore and self.sent.count(command) > 1:
                return m.Reply(status=2, sense=bytes([0x70, 0, 5, *bytes(9), 0x24, 0]))
            self.mode = command[10] & 0x0F
        return m.Reply()


_FAKE_RIPPER = """#!{python}
import json, pathlib, sys
if "--version" in sys.argv:
    print("cyanrip 0.9.4-rc3+platterpus.40 (platterpus-fork-g9559c6f)"); sys.exit(0)
arg = lambda name: sys.argv[sys.argv.index(name) + 1]
state = json.loads(pathlib.Path({state!r}).read_text())
track, cap = int(arg("-l")), state["cap"]
right = {{(3, 14): "59D352DD", (5, 40): "C96464AB"}}.get((track, cap), "0BADF00D")
folder = pathlib.Path(arg("-D")); folder.mkdir()
(folder / "track.flac").write_bytes(b"music"); (folder / "track.log").write_text("a log")
page = state["page"]
json.dump({{"drive_declared": {{
    "mode_sense_all_pages": [{{"page_control": "current", "answered": True, "bytes": page}}],
    "declared_at_exit": {{"capabilities_page": {{"bytes": page}}}}}},
    "rip": {{"track_state": [{{"number": track, "audio_ripped": not state.get("unread"),
        "eac_crc": None if state.get("unread") else right}}]}}}},
    open(arg("--diagnostics"), "w"))
sys.exit(state.get("exit", 0))
"""


@pytest.fixture
def rig(
    script: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[ModuleType, _FakeDrive, Path, dict[str, object]]:
    """The script with its drive, its ripper and the home folder all stood in for."""
    monkeypatch.setenv("HOME", str(tmp_path))
    ripper = tmp_path / ".local/bin/cyanrip"
    ripper.parent.mkdir(parents=True)
    state = tmp_path / "state.json"
    ripper.write_text(_FAKE_RIPPER.format(python=sys.executable, state=str(state)))
    ripper.chmod(0o755)
    drive = _FakeDrive(script)
    extra: dict[str, object] = {}

    class FakeHandle(script.Drive):  # type: ignore[name-defined, misc]
        """The script's own class, allow list and retries included, minus the device."""

        def __init__(self, *_: object) -> None:
            pass

        def __exit__(self, *_: object) -> None:
            state.write_text(
                json.dumps(
                    {"cap": drive.cap, "page": _speed_page(drive.cap).hex(), **extra}
                )
            )

        def send_once(self, command: bytes, length: int, timeout_ms: int) -> object:
            script.check_allowed(command)
            return drive.answer(command)

    monkeypatch.setattr(script, "Drive", FakeHandle)
    monkeypatch.setattr(script.time, "sleep", lambda _s: None)
    monkeypatch.setattr(script, "stay_awake", lambda: None)
    monkeypatch.setattr(script, "platterpus_is_open", lambda: False)
    monkeypatch.setattr(script, "downloads", lambda: tmp_path / "Downloads")
    return script, drive, tmp_path / "Downloads/output-platterpus", extra


def test_it_can_send_nothing_but_its_twelve_commands(script: ModuleType) -> None:
    """The list, whole. A new command in this file has to be added here as well."""
    assert {c.hex(" ") for c in script.MAY_SEND} == {
        "00 00 00 00 00 00",  # is a disc ready
        "12 00 00 00 fe 00",  # the drive's name
        "43 00 00 00 00 00 00 04 00 00",  # the disc's table of contents
        "3c 01 f4 00 00 00 00 01 00 00",  # read the settings page
        "5a 08 2a 00 00 00 00 00 ff 00",  # read the declared speed
        "1e 00 00 00 00 00",  # unlock the tray
        "1b 00 00 00 02 00",  # open it
        "1b 00 00 00 03 00",  # close it
        *(
            f"bb 00 00 00 fe 00 00 00 00 00 8{m} 00" for m in range(4)
        ),  # a mode, unsaved
    }


@pytest.mark.parametrize(
    "command",
    [
        "bb 00 00 00 fe 00 00 00 00 00 c1 00",  # the same mode, SAVED
        "bb 00 ff ff ff ff 00 00 00 00 00 00",  # a speed request
        "3b 01 fa 00 00 00 00 01 00 00",  # WRITE BUFFER: PureRead, and firmware
        "3c 02 f1 00 00 00 00 00 30 00",  # a page that holds the serial number
        "55 10 00 00 00 00 00 00 10 00",  # MODE SELECT
        "2a 00 00 00 00 00 00 00 01 00",  # writes a disc
        "a3 00 00 00 00 00 00 00 00 08 06 00",  # uses up a DVD region change
    ],
)
def test_every_other_command_is_refused(script: ModuleType, command: str) -> None:
    with pytest.raises(script.NotAllowed):
        script.check_allowed(bytes.fromhex(command))


def test_the_ripper_is_never_asked_to_look_a_disc_up(script: ModuleType) -> None:
    """Through the same guard as every rip argv of the app (Critical rule 5), and
    without `--read-c2`, which came with every link reset on file."""
    for track in script.RIGHT:
        argv = script.rip_command("cyanrip", track, "name")
        assert_metadata_lookup_disabled(argv)
        assert "--read-c2" not in argv
        assert argv[argv.index("-s") + 1] == "667"


def test_a_whole_run_reads_both_tracks_at_both_speeds_and_puts_the_drive_back(
    rig: tuple[ModuleType, _FakeDrive, Path, dict[str, object]],
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    script, drive, out, _ = rig
    assert script.main() == 0
    said = capsys.readouterr().out
    assert re.search(r"^3 +8 of 8 +0 of 8$", said, re.M), said
    assert re.search(r"^5 +0 of 8 +8 of 8$", said, re.M), said
    assert drive.mode == 2, "the drive was left in another mode"
    assert "every setting the same" in said
    archive = next(out.glob("tracksbyspeed*.tar.gz"))
    assert re.fullmatch(r"[A-Za-z0-9]+\.tar\.gz", archive.name)
    names = tarfile.open(archive).getnames()
    assert (
        sum(n.endswith(".json") for n in names) == 33
    )  # 32 records and the table's rows
    assert not [n for n in names if n.endswith(".flac")]
    assert not list(tmp_path.rglob("*.flac")), "the audio was left on the computer"
    assert (
        str(out.parent.parent)
        not in tarfile.open(archive)
        .extractfile(next(n for n in names if n.endswith("result.txt")))
        .read()
        .decode()
        .split("Send this one file")[0]
    )


def test_each_pair_of_loads_has_one_of_each_speed(script: ModuleType) -> None:
    for _ in range(20):
        order = script.plan()
        assert len(order) == 8
        assert all(set(order[i : i + 2]) == {14, 40} for i in range(0, 8, 2))


def test_stopping_early_keeps_what_was_read_and_puts_the_drive_back(
    rig: tuple[ModuleType, _FakeDrive, Path, dict[str, object]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    script, drive, out, _ = rig
    real = script.read_track

    def read_then_ctrl_c(*args: object) -> object:
        read = real(*args)
        signal.raise_signal(signal.SIGINT)
        return read

    monkeypatch.setattr(script, "read_track", read_then_ctrl_c)
    assert script.main() == 0
    assert "Stopped early" in capsys.readouterr().out
    assert drive.mode == 2
    assert len(json.loads(next(out.glob("*/reads.json")).read_text())) == 1


def test_another_disc_changes_nothing(
    rig: tuple[ModuleType, _FakeDrive, Path, dict[str, object]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    script, drive, _, _ = rig
    drive.lead_out = 200_000
    assert script.main() == 1
    assert "not the reference disc" in capsys.readouterr().out
    assert not [c for c in drive.sent if c[0] in (0xBB, 0x1B)]


def test_a_ripper_that_fails_twice_stops_the_test_and_the_drive_is_put_back(
    rig: tuple[ModuleType, _FakeDrive, Path, dict[str, object]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    script, drive, _, extra = rig
    extra.update(exit=74, unread=True)
    assert script.main() == 1
    said = capsys.readouterr().out
    assert "two reads in a row failed" in said and "FAILED" in said
    assert drive.mode == 2


def test_a_track_read_whole_with_read_errors_counts_by_its_own_checksum(
    rig: tuple[ModuleType, _FakeDrive, Path, dict[str, object]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The ripper exits 1 for that too (`cyanrip@9559c6f:src/cyanrip_main.c`, the
    end of the run). Taken as a failed read, two hard reads would end the test."""
    script, _, out, extra = rig
    extra["exit"] = 1
    assert script.main() == 0
    assert "FAILED" not in capsys.readouterr().out
    rows = json.loads(next(out.glob("*/reads.json")).read_text())
    assert len(rows) == 32
    assert {row["exit_code"] for row in rows} == {1}


def test_a_setting_that_will_not_go_back_is_said_with_what_to_do(
    rig: tuple[ModuleType, _FakeDrive, Path, dict[str, object]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    script, drive, _, _ = rig
    drive.refuse_restore = True
    assert script.main() == 1
    said = capsys.readouterr().out
    assert "could NOT be confirmed" in said and "Nothing was saved to it" in said


@pytest.mark.parametrize(
    "text",
    [
        "",
        "{}",
        "[]",
        "null",
        '{"drive_declared": 3}',
        '{"drive_declared": {"mode_sense_all_pages": [3]}}',
    ],
)
def test_a_record_that_cannot_be_read_says_nothing_and_never_raises(
    script: ModuleType, text: str
) -> None:
    assert script.parse_record(text, 5) == (None, None, None)


def test_a_filed_page_reads_as_the_speed_the_drive_declared(script: ModuleType) -> None:
    """The BDR-209D's own reply at the end of a filed record (evidence `aef5d48c`,
    `round47full1226`), which declared 14x."""
    reply = (
        "003E0000000000002A363F17F1632B2309A501000FA009A500001B901B900001"
        "000000001B90000600001B900000160D0000108A00000B07000006E4000002C2"
    )
    assert script.cap_in_pages(bytes.fromhex(reply)) == 14


def test_the_computer_may_sleep_again_when_the_test_ends(
    script: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing is left running: neither the helper nor the `sleep` it was given."""
    helper = tmp_path / "systemd-inhibit"
    helper.write_text('#!/bin/sh\nshift 4\n"$@"\n')
    helper.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    awake = script.stay_awake()
    assert awake is not None
    assert os.getpgid(awake.pid) != os.getpgid(0), "Ctrl+C would end it early"
    script.let_sleep(awake)
    assert awake.returncode is not None
    until = time.monotonic() + 5
    with pytest.raises(ProcessLookupError):
        while time.monotonic() < until:
            os.killpg(awake.pid, 0)
            time.sleep(0.02)


def test_the_drive_call_itself_reports_a_refusal_by_linux(
    script: ModuleType, tmp_path: Path
) -> None:
    """The one part the stand-ins skip: the real header, buffers and ioctl. A plain
    file is no drive, so Linux declines, and that is an answer and not a crash."""
    plain = tmp_path / "plain"
    plain.write_bytes(b"")
    with script.Drive(str(plain)) as drive:
        reply = drive.send(script.SETTINGS_PAGE, 256)
    assert not reply.ok
    assert reply.why().startswith("not sent: ")


def test_the_script_runs_on_its_own_and_stops_where_there_is_no_ripper(
    tmp_path: Path,
) -> None:
    """As the owner starts it: a plain `python3`, none of our packages, another folder."""
    done = subprocess.run(
        [sys.executable, "-I", str(_SCRIPT)],
        env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"},
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 1
    assert "ripper is not installed" in done.stdout
    assert not done.stderr
