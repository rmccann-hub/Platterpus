#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Tracks 3 and 5 of the reference disc, read at both of the drive's read speeds.

HOW TO RUN IT (about 45 minutes, and nothing to do while it runs):

    1. Put the reference disc in the drive and close Platterpus.
    2. Open a terminal and run:   python3 ~/Downloads/tracksbyspeed.py
    3. Send the one file it names at the end.

The tray opens and closes by itself eight times. Ctrl+C stops it early: it
finishes the read it is on, puts the drive back, and what it has still counts.

WHAT IT ASKS (TASKS R441). This Pioneer BDR-209D declares a top read speed of
14x at some disc loads and 40x at others. In the filed records track 5 has read
right almost only at 40x, and track 3 almost only at 14x. Pioneer's quiet mode at
the moment a disc loads chooses which (measured by the owner, 2026-12-26). So the
test chooses: it sets the mode, loads the disc again, and reads both tracks twice.

WHAT IT DOES TO THE DRIVE. It changes one setting, the quiet mode, WITHOUT
SAVING IT, and puts the old value back at the end. Cutting the power also clears
it. The owner allowed this one change in this one test on 2026-12-26. Every
command it may send is on the list below (``MAY_SEND``); it refuses all others,
the form that saves included. It writes no disc and needs no root.

WHY IT IS NOT A STEP OF A TEST IN THE APP. The app sends the drive no commands of
its own, and one question asked once is no reason to start. If the answer is
worth keeping, the command belongs in the ripper, behind a flag.

Python's standard library only.
"""

from __future__ import annotations

import ctypes
import datetime
import errno
import fcntl
import json
import os
import random
import shutil
import signal
import subprocess
import sys
import tarfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Final

DEVICE: Final[str] = "/dev/sr0"
#: The drive's AccurateRip read offset, which every filed rip of this disc used.
OFFSET: Final[int] = 667
#: The value AccurateRip matches for each track, as the ripper prints it.
RIGHT: Final[dict[int, str]] = {3: "59D352DD", 5: "C96464AB"}
#: The reference disc: its track count and the block its lead-out starts at.
DISC_TRACKS: Final[int] = 14
DISC_LEAD_OUT: Final[int] = 268_707

#: Pioneer's quiet modes, by the number the drive reports.
MODES: Final[dict[int, str]] = {0: "Standard", 1: "Performance", 2: "Quiet", 3: "Persistent Quiet"}
#: The mode to load the disc in for each declared top speed we want.
MODE_FOR_CAP: Final[dict[int, int]] = {14: 1, 40: 2}
PAIRS: Final[int] = 4  # loads at each speed; each pair is one of each, in random order
ROUNDS: Final[int] = 2  # reads of each track at each load

#: Seconds one read took in the filed records: (track, declared top speed).
USUAL_SECONDS: Final[dict[tuple[int, int], int]] = {(3, 14): 108, (3, 40): 53, (5, 14): 81, (5, 40): 42}
LOAD_SECONDS: Final[int] = 25
READ_LIMIT_SECONDS: Final[int] = 600

# --- What may be sent to the drive ------------------------------------------


def quiet_command(mode: int) -> bytes:
    """Pioneer's command for a quiet mode, in the form that is NOT saved.

    The saved form has 0x40 set as well (``Cm`` where this has ``8m``). It is not
    built anywhere in this file, and ``check_allowed`` would refuse it.
    """
    return bytes([0xBB, 0, 0, 0, 0xFE, 0, 0, 0, 0, 0, 0x80 | mode, 0])


TEST_READY: Final[bytes] = bytes(6)
INQUIRY: Final[bytes] = bytes([0x12, 0, 0, 0, 0xFE, 0])
READ_TOC: Final[bytes] = bytes([0x43, 0, 0, 0, 0, 0, 0, 4, 0, 0])
SETTINGS_PAGE: Final[bytes] = bytes([0x3C, 0x01, 0xF4, 0, 0, 0, 0, 1, 0, 0])
SPEED_PAGE: Final[bytes] = bytes([0x5A, 0x08, 0x2A, 0, 0, 0, 0, 0, 0xFF, 0])
UNLOCK_TRAY: Final[bytes] = bytes([0x1E, 0, 0, 0, 0, 0])  # Linux locks it at each disc load
OPEN_TRAY: Final[bytes] = bytes([0x1B, 0, 0, 0, 2, 0])
CLOSE_TRAY: Final[bytes] = bytes([0x1B, 0, 0, 0, 3, 0])

#: Every command this file can send, whole. An allow list: anything else is
#: refused before it reaches the drive.
MAY_SEND: Final[frozenset[bytes]] = frozenset(
    {TEST_READY, INQUIRY, READ_TOC, SETTINGS_PAGE, SPEED_PAGE, UNLOCK_TRAY, OPEN_TRAY, CLOSE_TRAY}
    | {quiet_command(mode) for mode in MODES}
)


class Stop(Exception):
    """The test cannot go on; the message says why, in words for the owner."""


class NotAllowed(Exception):
    """This file declined to send a command that is not on its list."""


def check_allowed(command: bytes) -> None:
    """Refuse any command that is not, byte for byte, on the list."""
    if command not in MAY_SEND:
        raise NotAllowed(f"command {command.hex(' ')} is not on this test's list")


# --- Talking to the drive (as the owner's own test did, 2026-12-26) ----------

SG_IO: Final[int] = 0x2285


class SgIoHeader(ctypes.Structure):
    """Linux's ``sg_io_hdr``: one command to the drive and where its answer goes."""

    _fields_ = [
        ("interface_id", ctypes.c_int),
        ("dxfer_direction", ctypes.c_int),
        ("cmd_len", ctypes.c_ubyte),
        ("mx_sb_len", ctypes.c_ubyte),
        ("iovec_count", ctypes.c_ushort),
        ("dxfer_len", ctypes.c_uint),
        ("dxferp", ctypes.c_void_p),
        ("cmdp", ctypes.c_void_p),
        ("sbp", ctypes.c_void_p),
        ("timeout", ctypes.c_uint),
        ("flags", ctypes.c_uint),
        ("pack_id", ctypes.c_int),
        ("usr_ptr", ctypes.c_void_p),
        ("status", ctypes.c_ubyte),
        ("masked_status", ctypes.c_ubyte),
        ("msg_status", ctypes.c_ubyte),
        ("sb_len_wr", ctypes.c_ubyte),
        ("host_status", ctypes.c_ushort),
        ("driver_status", ctypes.c_ushort),
        ("resid", ctypes.c_int),
        ("duration", ctypes.c_uint),
        ("info", ctypes.c_uint),
    ]


@dataclass(frozen=True)
class Reply:
    """The drive's answer to one command."""

    data: bytes = b""
    status: int = 0
    host: int = 0
    sense: bytes = b""
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.status == 0 and self.host == 0

    @property
    def reason(self) -> tuple[int, int, int] | None:
        """The drive's own reason for a refusal: sense key, ASC, ASCQ."""
        s = self.sense
        if len(s) >= 14 and s[0] & 0x7F in (0x70, 0x71):
            return s[2] & 0x0F, s[12], s[13]
        if len(s) >= 4 and s[0] & 0x7F in (0x72, 0x73):
            return s[1] & 0x0F, s[2], s[3]
        return None

    def why(self) -> str:
        if self.error:
            return f"not sent: {self.error}"
        if self.reason:
            return "refused, sense {:x}/{:02x}/{:02x}".format(*self.reason)
        return f"failed, status {self.status:02x} host {self.host:02x}"


class Drive:
    """The drive, opened for this file alone and closed again for each rip.

    ``O_EXCL`` makes Linux refuse when another program holds the drive that way,
    so a player or Platterpus in the middle of something is noticed and not
    talked over. The desktop looks at every new disc for a moment, so a busy
    drive is asked again for a while first.
    """

    def __init__(self, path: str = DEVICE, wait_seconds: float = 40.0) -> None:
        until = time.monotonic() + wait_seconds
        while True:
            try:
                self.fd: int = os.open(path, os.O_RDWR | os.O_EXCL | os.O_NONBLOCK)
                return
            except OSError as exc:
                if exc.errno != errno.EBUSY or time.monotonic() > until:
                    raise
            time.sleep(1)

    def __enter__(self) -> Drive:
        return self

    def __exit__(self, *_: object) -> None:
        os.close(self.fd)

    def send(self, command: bytes, length: int = 0, timeout_ms: int = 30_000) -> Reply:
        """Send one listed command, asking again when the drive only had news to give."""
        check_allowed(command)
        reply = Reply()
        for _ in range(4):
            reply = self.send_once(command, length, timeout_ms)
            if reply.reason is None or reply.reason[0] != 6:  # 6: "something changed", not a refusal
                break
        return reply

    def send_once(self, command: bytes, length: int, timeout_ms: int) -> Reply:
        check_allowed(command)
        cmd = ctypes.create_string_buffer(command, len(command))
        buf = ctypes.create_string_buffer(max(length, 1))
        sense = ctypes.create_string_buffer(64)
        h = SgIoHeader()
        h.interface_id = ord("S")
        h.dxfer_direction = -3 if length else -1  # from the drive, or no data
        h.cmd_len, h.mx_sb_len, h.dxfer_len = len(command), 64, length
        h.dxferp = ctypes.addressof(buf) if length else None
        h.cmdp, h.sbp = ctypes.addressof(cmd), ctypes.addressof(sense)
        h.timeout = timeout_ms
        try:
            fcntl.ioctl(self.fd, SG_IO, h)
        except OSError as exc:
            return Reply(error=os.strerror(exc.errno or 0))
        got = max(0, length - max(0, h.resid))
        return Reply(buf.raw[:got], h.status, h.host_status, sense.raw[: h.sb_len_wr])


def settings_page(drive: Drive) -> bytes:
    """The drive's 256-byte settings page; byte 2 is the quiet mode now, byte 3 the saved one."""
    reply = drive.send(SETTINGS_PAGE, 256)
    if not reply.ok or len(reply.data) != 256 or reply.data[2] not in MODES or reply.data[3] not in MODES:
        raise Stop("the drive did not say which quiet mode it is in")
    return reply.data


def cap_in_pages(pages: bytes) -> int | None:
    """The top read speed declared in a MODE SENSE reply, as a CD speed (14, 40, 126), or None."""
    if len(pages) < 8:
        return None
    at = 8 + int.from_bytes(pages[6:8], "big")
    while at + 2 <= len(pages):
        if pages[at] & 0x3F == 0x2A and at + 10 <= len(pages):
            return round(int.from_bytes(pages[at + 8 : at + 10], "big") / 176.4)
        at += 2 + pages[at + 1]
    return None


def declared_cap(drive: Drive) -> int | None:
    reply = drive.send(SPEED_PAGE, 0xFF)
    return cap_in_pages(reply.data) if reply.ok else None


def disc_problem(drive: Drive) -> str | None:
    """None when the reference disc is in, and otherwise what is wrong, in words."""
    reply = drive.send(READ_TOC, 0x400)
    if not reply.ok or len(reply.data) < 12:
        return f"no audio CD could be read ({reply.why()})"
    end = min(len(reply.data), 2 + int.from_bytes(reply.data[:2], "big"))
    starts = {reply.data[i + 2]: int.from_bytes(reply.data[i + 4 : i + 8], "big") for i in range(4, end - 7, 8)}
    if len(starts) - 1 != DISC_TRACKS or starts.get(0xAA) != DISC_LEAD_OUT:
        return "this is not the reference disc (14 tracks, 59 minutes)"
    return None


def set_mode(drive: Drive, mode: int) -> None:
    """Set a quiet mode without saving it, and check the drive took it."""
    reply = drive.send(quiet_command(mode))
    if not reply.ok:
        raise Stop(f"the drive did not take the mode {MODES[mode]} ({reply.why()})")
    time.sleep(1)
    if settings_page(drive)[2] != mode:
        raise Stop(f"the drive accepted the mode {MODES[mode]} and did not change to it")


def reload_disc(drive: Drive) -> None:
    """Open the tray, close it, and wait until the disc can be read."""
    reply = Reply()
    for _ in range(5):
        drive.send(UNLOCK_TRAY)
        reply = drive.send(OPEN_TRAY, 0, 60_000)
        if reply.ok or reply.reason is None or reply.reason[:2] != (5, 0x53):  # 5/53: tray locked
            break
        time.sleep(1)
    if not reply.ok:
        raise Stop(f"the tray did not open ({reply.why()})")
    time.sleep(2)
    drive.send(CLOSE_TRAY, 0, 90_000)
    until = time.monotonic() + 60
    while time.monotonic() < until:
        reply = drive.send(TEST_READY)
        if reply.ok:
            return
        time.sleep(0.5)
    raise Stop(f"the disc could not be read again after the tray closed ({reply.why()})")


# --- One read, by the ripper Platterpus uses ---------------------------------


@dataclass(frozen=True)
class Read:
    """One read of one track, and the speed the drive declared at both its ends."""

    name: str
    load: int
    wanted_cap: int
    track: int
    cap_at_start: int | None
    cap_at_end: int | None
    crc: str | None
    seconds: int
    exit_code: int | None

    @property
    def right(self) -> bool:
        return self.crc == RIGHT[self.track]

    @property
    def state(self) -> int | None:
        """The declared top speed the whole read ran under; None if it moved or was not read."""
        return self.cap_at_start if self.cap_at_start == self.cap_at_end else None


def rip_command(ripper: str, track: int, name: str) -> list[str]:
    """The ripper's command line for one read of one track.

    As our drive tests send it (``rig_scripts/drivecap.txt``), without
    ``--read-c2``: all thirteen link resets on file came with it, on track 3.
    ``-N`` keeps the ripper from looking the disc up, as in every rip of ours.
    """
    args = ["-N", "-G", "-U", "-W", "-d", DEVICE, "-s", str(OFFSET), "-o", "flac", "-r", "5"]
    return [ripper, *args, "-l", str(track), "-D", name, "--diagnostics", f"{name}.json"]


def parse_record(text: str, track: int) -> tuple[int | None, int | None, str | None]:
    """(speed at the start, speed at the end, the track's CRC) from the ripper's record.

    Never raises: a record that cannot be read gives None for what it did not say.
    """
    try:
        record = json.loads(text)
        declared = record["drive_declared"]
        start = next(
            (
                cap_in_pages(bytes.fromhex(page["bytes"]))
                for page in declared.get("mode_sense_all_pages") or []
                if page.get("page_control") == "current" and page.get("bytes")
            ),
            None,
        )
        at_exit = ((declared.get("declared_at_exit") or {}).get("capabilities_page") or {}).get("bytes")
        end = cap_in_pages(bytes.fromhex(at_exit)) if at_exit else None
        crc = next(
            (
                str(t["eac_crc"]).upper()
                for t in (record.get("rip") or {}).get("track_state") or []
                if t.get("number") == track and t.get("audio_ripped") and t.get("eac_crc")
            ),
            None,
        )
    except (ValueError, KeyError, TypeError, AttributeError, IndexError):
        return None, None, None
    return start, end, crc


def read_track(ripper: str, folder: Path, load: int, wanted_cap: int, track: int, turn: int) -> Read:
    """Rip one track once, keep its log and record, and remove its audio."""
    name = f"load{load:02d}track{track:02d}read{turn:02d}"
    began = time.monotonic()
    code: int | None = None
    with (folder / f"{name}.txt").open("wb") as out:
        # Its own session, so Ctrl+C in this terminal ends the test after the
        # read and does not cut the read off (a stopped reader can hold the drive).
        child = subprocess.Popen(
            rip_command(ripper, track, name),
            cwd=folder,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            code = child.wait(READ_LIMIT_SECONDS)
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, signal.SIGTERM)
            try:
                code = child.wait(30)
            except subprocess.TimeoutExpired:
                code = None
    seconds = round(time.monotonic() - began)
    # Only the ripper's log and record are kept: they prove the read, and music
    # is never sent to anyone. This is the folder this read made and no other.
    for audio in (folder / name).rglob("*.flac"):
        audio.unlink()
    record = folder / f"{name}.json"
    text = record.read_text(encoding="utf-8", errors="replace") if record.is_file() else ""
    # Whether the track was read is the record's to say, not the exit code's: the
    # ripper also exits 1 for a track read whole with read errors in it, and that
    # is an answer (a wrong checksum), not a failure. The code is kept beside it.
    start, end, crc = parse_record(text, track)
    return Read(name, load, wanted_cap, track, start, end, crc, seconds, code)


# --- The test ----------------------------------------------------------------


class Log:
    """Says each line on the screen and in the folder's own log."""

    def __init__(self, path: Path) -> None:
        self.file = path.open("w", encoding="utf-8")

    def say(self, text: str = "") -> None:
        self.file.write(text + "\n")
        self.file.flush()
        try:
            print(text, flush=True)
        except OSError:
            pass  # the terminal was closed; the file still has it


class StopAsked:
    """Set by Ctrl+C or by closing the terminal, and looked at between reads."""

    def __init__(self) -> None:
        self.yes: bool = False

    def __call__(self, *_: object) -> None:
        self.yes = True
        try:
            print("\nStopping after this read, then the drive is put back. Please wait.", flush=True)
        except OSError:
            pass


def plan(pairs: int = PAIRS) -> list[int]:
    """The speed wanted at each load: pairs of one each, each pair in random order.

    Random, so that a drift over the test (heat, say) cannot pass for the speed's
    doing; in pairs, so that a test stopped early has as many of each.
    """
    order: list[int] = []
    for _ in range(pairs):
        pair = list(MODE_FOR_CAP)
        random.shuffle(pair)
        order.extend(pair)
    return order


def minutes_left(order: list[int]) -> int:
    seconds = sum(LOAD_SECONDS + ROUNDS * sum(USUAL_SECONDS[t, cap] for t in RIGHT) for cap in order)
    return max(1, round(seconds / 60))


def load_at(log: Log, cap: int) -> None:
    """Load the disc in the mode that gives this speed; once more if it did not."""
    with Drive() as drive:
        set_mode(drive, MODE_FOR_CAP[cap])
        for attempt in (1, 2):
            reload_disc(drive)
            got = declared_cap(drive)
            if got == cap:
                break
            log.say(f"  the drive says {got}x and not {cap}x" + ("; loading once more" if attempt == 1 else ""))


def table(reads: list[Read]) -> list[str]:
    lines = ["Track   Right at 14x   Right at 40x"]
    for track in RIGHT:
        cells = []
        for cap in MODE_FOR_CAP:
            those = [r for r in reads if r.track == track and r.state == cap and r.crc]
            cells.append(f"{sum(r.right for r in those)} of {len(those)}")
        lines.append(f"{track:<8}{cells[0]:<15}{cells[1]}")
    left_out = sum(1 for r in reads if r.state not in MODE_FOR_CAP or not r.crc)
    if left_out:
        lines.append(f"Not counted: {left_out} (the read failed, or the speed moved during it)")
    return lines


def run_reads(ripper: str, folder: Path, log: Log, stop: StopAsked, reads: list[Read]) -> None:
    """Every load and every read, adding to ``reads`` as they finish."""
    order = plan()
    log.say(f"Order of the loads: {', '.join(f'{cap}x' for cap in order)}")
    failed_in_a_row = 0
    for number, cap in enumerate(order, 1):
        if stop.yes:
            return
        log.say(f"\nLoad {number} of {len(order)}, for {cap}x. About {minutes_left(order[number - 1 :])} minutes left.")
        load_at(log, cap)
        for turn in range(1, ROUNDS + 1):
            tracks = list(RIGHT)
            random.shuffle(tracks)
            for track in tracks:
                if stop.yes:
                    return
                read = read_track(ripper, folder, number, cap, track, turn)
                reads.append(read)
                answer = "right" if read.right else f"wrong ({read.crc})" if read.crc else "FAILED"
                moved = "" if read.state else f", speed {read.cap_at_start}x then {read.cap_at_end}x"
                log.say(f"  track {track}: {answer}, at {read.cap_at_start}x, {read.seconds} s{moved}")
                failed_in_a_row = 0 if read.crc else failed_in_a_row + 1
                if failed_in_a_row == 2:
                    raise Stop(f"two reads in a row failed; the ripper's own words are in {read.name}.txt")


def put_back(log: Log, before: bytes) -> bool:
    """Set the quiet mode the drive had, and compare its whole settings page with the start."""
    for _ in range(3):
        try:
            with Drive() as drive:
                set_mode(drive, before[2])
                if settings_page(drive) == before:
                    log.say(f"\nThe drive is back as it was: {MODES[before[2]]}, every setting the same.")
                    return True
        except (OSError, Stop) as exc:
            log.say(f"  putting the setting back: {exc}")
        time.sleep(5)
    log.say("\nThe drive's setting could NOT be confirmed. Nothing was saved to it: shut the computer")
    log.say("down fully and start it again, and the drive goes back to its saved setting by itself.")
    return False


def downloads() -> Path:
    """The desktop's Downloads folder, whatever its name in the owner's language."""
    try:
        asked = subprocess.run(["xdg-user-dir", "DOWNLOAD"], capture_output=True, text=True, timeout=10, check=False)
        found = Path(asked.stdout.strip())
        if asked.stdout.strip() and found.is_dir() and found != Path.home():
            return found
    except (OSError, subprocess.SubprocessError):
        pass
    return Path.home() / "Downloads"


def platterpus_is_open() -> bool:
    """Whether Platterpus runs now: it looks at each new disc itself, which would disturb this."""
    for entry in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            words = entry.read_bytes().decode("utf-8", "replace").split("\0")
        except OSError:
            continue  # it ended meanwhile, or belongs to someone else
        first = words[0]
        if Path(first).name.lower().startswith("platterpus") or "/.mount_platt" in first.lower():
            return True
        if any(pair == ("-m", "platterpus") for pair in zip(words, words[1:], strict=False)):
            return True
    return False


def stay_awake() -> subprocess.Popen[bytes] | None:
    """Ask the desktop not to sleep while this runs; None where that cannot be asked."""
    if shutil.which("systemd-inhibit") is None:
        return None
    why = ["--what=sleep:idle", "--who=Platterpus test", "--why=Reading a disc", "--mode=block"]
    quiet = subprocess.DEVNULL
    try:
        # Its own session, so Ctrl+C here does not end it before the drive is put back.
        return subprocess.Popen(
            ["systemd-inhibit", *why, "sleep", "7200"],
            stdin=quiet,
            stdout=quiet,
            stderr=quiet,
            start_new_session=True,
        )
    except OSError:
        return None


def let_sleep(awake: subprocess.Popen[bytes]) -> None:
    """End what ``stay_awake`` started, the ``sleep`` inside it included."""
    try:
        os.killpg(awake.pid, signal.SIGTERM)
        awake.wait(10)
    except (OSError, subprocess.TimeoutExpired):
        pass  # it ends by itself in two hours at most


def ripper_version(ripper: str) -> str:
    """The ripper's own first line about itself. Starting its container can take a while."""
    try:
        asked = subprocess.run(
            [ripper, "--version"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120, check=False
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise Stop(f"the ripper did not start ({exc})") from exc
    said = (asked.stdout + asked.stderr).strip()
    if "platterpus-fork" not in said:
        raise Stop("the ripper is not the build Platterpus installs; open Platterpus and run its setup")
    return next(line for line in said.splitlines() if "platterpus-fork" in line).strip()


def main() -> int:
    ripper = str(Path.home() / ".local/bin/cyanrip")
    if not os.access(ripper, os.X_OK):
        print("Platterpus's ripper is not installed. Open Platterpus and run its setup first.")
        return 1
    if platterpus_is_open():
        print("Platterpus is open. Close it, then run this again.")
        return 1
    stamp = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dt%H%M%Sz")
    home = downloads() / "output-platterpus"
    folder = home / f"tracksbyspeed{stamp}"
    folder.mkdir(parents=True)
    log = Log(folder / "result.txt")
    stop = StopAsked()
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, stop)
    reads: list[Read] = []
    before: bytes | None = None
    awake: subprocess.Popen[bytes] | None = None
    good = False
    try:
        log.say(f"Tracks 3 and 5 at both read speeds, {stamp}, Linux {os.uname().release}")
        log.say(f"Ripper: {ripper_version(ripper)}")
        with Drive() as drive:
            who = drive.send(INQUIRY, 0xFE)
            if not who.ok or who.data[8:16] != b"PIONEER " or b"BDR-209D" not in who.data[16:32]:
                raise Stop("this is not the Pioneer BDR-209D; nothing was changed")
            problem = disc_problem(drive)
            if problem:
                raise Stop(f"{problem}; nothing was changed")
            start = settings_page(drive)
            log.say(f"Drive: BDR-209D firmware {who.data[32:36].decode('ascii', 'replace')}")
            log.say(f"Quiet mode now {MODES[start[2]]}, saved {MODES[start[3]]}; it declares {declared_cap(drive)}x")
        awake = stay_awake()
        if awake is None:
            log.say("The computer could not be kept awake from here; please keep it from going to sleep.")
        before = start  # from here on there is something to put back
        run_reads(ripper, folder, log, stop, reads)
        good = True
        if stop.yes:
            log.say("\nStopped early, as you asked. What was read still counts.")
    except Stop as why:
        log.say(f"\nSTOPPED: {why}.")
    except OSError as exc:
        busy = " Something else is using the drive: close it and try again." if exc.errno == errno.EBUSY else ""
        log.say(f"\nSTOPPED: {exc.strerror or exc}.{busy}")
    finally:
        if before is not None:
            good = put_back(log, before) and good
        if awake is not None:
            let_sleep(awake)
    if reads:
        log.say()
        for line in table(reads):
            log.say(line)
    rows = [asdict(r) | {"right": r.right, "state": r.state} for r in reads]
    (folder / "reads.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    log.file.flush()
    archive = home / f"tracksbyspeed{stamp}.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        # No owner names, and music never goes in, whatever a read left behind.
        def clean(item: tarfile.TarInfo) -> tarfile.TarInfo | None:
            item.uid = item.gid = 0
            item.uname = item.gname = ""
            return None if item.name.lower().endswith(".flac") else item

        tar.add(folder, arcname=folder.name, filter=clean)
    log.say("\nSend this one file:")
    log.say(f"  {archive}")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
