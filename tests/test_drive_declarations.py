"""TASKS R152: the drive's declarations, read once at drive setup and saved per drive.

The owner's rule of 2026-11-12: test the drive once, up front, save it to its
profile. Covers each link: the pure reader (`drive_declarations`), the probe's
argv and record handling (`adapters/drive_declarations_probe`), the setup worker,
the dialog's automatic run, and the main window saving it to the profile. No
drive is attached here: the ripper is a stand-in that writes a synthetic record,
so what only a real drive can prove (that cyanrip prints and records these on a
given drive) is the hardware run's, and is said so in the commit.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest
from conftest import stop_window_threads
from hypothesis import given, settings
from hypothesis import strategies as st
from PySide6.QtWidgets import QApplication
from test_cache_check_auto import _CacheBackend, _RecordingDialog
from test_ui_main_window import _PIONEER, _PIONEER_FP, _make_window, _pin_pioneer

from platterpus import drive_declarations
from platterpus.adapters import drive_declarations_probe, rip_backend
from platterpus.adapters.cyanrip_backend import CyanripImpl
from platterpus.adapters.rip_backend import RipError
from platterpus.cache_check_plan import MEASURED, START, decide_auto_check
from platterpus.drive_declarations import DeclarationsReading, DriveDeclarations
from platterpus.drive_profile_store import DriveProfileStore
from platterpus.drive_profiles import DriveProfile
from platterpus.still_moving import SETUP_LOOK
from platterpus.ui.drive_setup_dialog import DriveSetupDialog
from platterpus.workers.drive_setup_worker import DriveSetupResult, DriveSetupWorker

#: The fork build our pin installs reads as a fork banner tag.
_FORK_TAG = "platterpus-fork 1280aa4"


def _mode_sense_reply(
    *, lock_byte: int, max_kb: int = 7056, current_kb: int = 7056
) -> str:
    """A MODE SENSE (10) reply carrying one page 2Ah, as hex (synthetic)."""
    page = bytearray(22)
    page[0], page[1] = 0x2A, 20
    page[6] = lock_byte
    page[8:10] = max_kb.to_bytes(2, "big")
    page[14:16] = current_kb.to_bytes(2, "big")
    header = bytearray(8)
    header[0:2] = (6 + len(page)).to_bytes(2, "big")
    return (bytes(header) + bytes(page)).hex().upper()


def _record(lock_byte: int = 0x01, **kw: int) -> dict[str, object]:
    return {
        "drive_declared": {
            "mode_sense_all_pages": [
                {
                    "page_control": "current",
                    "answered": True,
                    "length": 30,
                    "truncated": False,
                    "bytes": _mode_sense_reply(lock_byte=lock_byte, **kw),
                }
            ]
        }
    }


_OUTPUT = (
    "Opening drive...\n"
    "C2 errors:      unsupported by drive\n"
    "Accurate stream: declared supported by drive (capabilities page, not measured)\n"
    "AccurateRip ID: 0012ABCD-00AA00AA-AABBCCDD\n"
)


# --- The pure reader ----------------------------------------------------------


def test_the_two_lines_the_cap_and_the_lock_bits_are_read() -> None:
    declared = drive_declarations.from_probe(
        _OUTPUT, _record(0x03), read_at="2026-12-03T02:24:14+00:00", probe="p"
    )
    assert declared.accurate_stream == "declared_supported"
    assert declared.accurate_stream_reason == "capabilities page, not measured"
    assert declared.c2 == "not_declared"
    assert declared.max_read_kb == 7056 and declared.cap_x() == 40.0
    assert declared.lock_supported is True and declared.lock_state is True


@pytest.mark.parametrize(
    ("byte", "expected"),
    [
        (0x00, (False, False)),
        (0x01, (True, False)),
        (0x02, (False, True)),
        (0xFC, (False, False)),
    ],
)
def test_lock_state_is_page_2ah_byte_6_bit_1_and_nothing_else(
    byte: int, expected: tuple[bool, bool]
) -> None:
    """Bit 1 is the lock state, bit 0 the ability to lock; no other bit moves either."""
    assert drive_declarations.lock_bits(_record(byte)) == expected


def test_nothing_read_is_not_read_never_no() -> None:
    declared = drive_declarations.from_probe(
        "", None, read_at="", probe="p", note="why"
    )
    assert declared.accurate_stream == "not_present" and declared.c2 == "not_present"
    assert declared.lock_state is None and declared.lock_supported is None
    assert declared.max_read_kb is None and declared.cap_x() is None
    assert not drive_declarations.read_anything(declared)
    assert drive_declarations.lock_bits({"drive_declared": None}) == (None, None)


def test_the_disc_accuraterip_id_is_read_lower_case() -> None:
    assert (
        drive_declarations.accuraterip_disc_id(_OUTPUT) == "0012abcd-00aa00aa-aabbccdd"
    )
    assert drive_declarations.accuraterip_disc_id("AccurateRip ID: nope") == ""


def test_the_saved_record_round_trips_through_the_profile_store(tmp_path: Path) -> None:
    declared = drive_declarations.from_probe(
        _OUTPUT, _record(0x01), read_at="2026-12-03T02:24:14+00:00", probe="p"
    )
    path = tmp_path / "drive_profiles.json"
    store = DriveProfileStore(path=path)
    store.upsert(
        DriveProfile(fingerprint="vm:x", vendor="V", model="M", declared=declared)
    )
    store.save()
    loaded = DriveProfileStore.load(path).get("vm:x")
    assert loaded is not None and loaded.declared == declared
    # An older file, with no `declared`, loads as not read.
    raw = json.loads(path.read_text())
    del raw["profiles"]["vm:x"]["declared"]
    path.write_text(json.dumps(raw))
    old = DriveProfileStore.load(path).get("vm:x")
    assert old is not None and old.declared is None


_JSONISH = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=40),
    lambda inner: (
        st.lists(inner, max_size=4)
        | st.dictionaries(st.text(max_size=12), inner, max_size=4)
    ),
    max_leaves=12,
)


@settings(max_examples=150, deadline=None)
@given(output=st.text(max_size=300), record=_JSONISH)
def test_the_reader_never_raises(output: str, record: object) -> None:
    """A parser of external output never raises (Code conventions)."""
    declared = drive_declarations.from_probe(output, record, read_at="", probe="")
    drive_declarations.lock_bits(record)
    drive_declarations.accuraterip_disc_id(output)
    drive_declarations.from_dict(record)
    assert (
        drive_declarations.from_dict(drive_declarations.to_dict(declared)) == declared
    )


# --- The probe ------------------------------------------------------------------


def _fake_capture(
    calls: list[dict[str, Any]],
    *,
    output: str = _OUTPUT,
    rc: int = 0,
    record: object = None,
) -> Callable[..., tuple[int, str]]:
    """Stands in for `run_capture`: records the call and writes the record where
    cyanrip would, in the child's working folder, under the name it was given."""

    def run(tool: str, binary: str, args: list[str], **kw: Any) -> tuple[int, str]:
        calls.append({"binary": binary, "args": list(args), **kw})
        if "--diagnostics" in args and record is not None:
            name = args[args.index("--diagnostics") + 1]
            (kw["cwd"] / name).write_text(json.dumps(record))
        return rc, output

    return run


def test_the_probe_sends_the_fork_its_argv_through_the_chokepoint_and_reads_the_record(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        drive_declarations_probe,
        "run_capture",
        _fake_capture(calls, record=_record(0x03)),
    )
    reading = drive_declarations_probe.probe(
        "/home/u/.local/bin/cyanrip", "/dev/sr0", _FORK_TAG
    )

    args = calls[0]["args"]
    assert calls[0]["binary"] == "/home/u/.local/bin/cyanrip"
    assert args[:6] == ["-I", "-N", "-l", "1", "-d", "/dev/sr0"]
    assert "--read-vendor-settings" in args and "--diagnostics" in args
    assert calls[0]["slot"] == "declarations"
    assert calls[0]["moving"].limits is SETUP_LOOK  # not one length for every drive
    assert calls[0]["cwd"] is not None and not calls[0]["cwd"].exists(), (
        "the record's temporary folder was left behind"
    )
    assert reading.declarations is not None
    assert reading.declarations.probe == drive_declarations.PROBE_WORDS
    assert reading.declarations.lock_state is True
    assert reading.declarations.cap_x() == 40.0
    assert reading.disc_accuraterip_id == "0012abcd-00aa00aa-aabbccdd"
    assert reading.error == ""


def test_a_disc_with_no_track_1_is_asked_for_every_track(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """cyanrip refuses `-l 1` there, before it reads anything (TASKS R532)."""
    calls: list[dict[str, Any]] = []
    answer = _fake_capture(calls, record=_record(0x03))

    def run(name: str, binary: str, args: Any, **kw: Any) -> tuple[int, str]:
        if "-l" in args:
            calls.append({"args": list(args)})
            return 64, "Invalid rip index 1, list has 2 tracks!\n"
        return answer(name, binary, args, **kw)

    monkeypatch.setattr(drive_declarations_probe, "run_capture", run)
    reading = drive_declarations_probe.probe("cyanrip", "/dev/sr0", _FORK_TAG)
    assert ["-l" in call["args"] for call in calls] == [True, False]
    assert reading.error == "" and reading.declarations is not None


def test_a_stock_build_gets_no_vendor_read_and_only_the_two_lines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(drive_declarations_probe, "run_capture", _fake_capture(calls))
    reading = drive_declarations_probe.probe("cyanrip", "/dev/sr0", "release")
    assert calls[0]["args"] == ["-I", "-N", "-l", "1", "-d", "/dev/sr0"]
    assert reading.declarations is not None
    assert reading.declarations.probe == drive_declarations.PROBE_WORDS_PLAIN
    assert reading.declarations.c2 == "not_declared"
    assert reading.declarations.lock_state is None


def test_a_probe_that_declares_nothing_says_the_rippers_sentence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        drive_declarations_probe,
        "run_capture",
        _fake_capture(calls, output="No disc in drive!\n", rc=1),
    )
    reading = drive_declarations_probe.probe("cyanrip", "/dev/sr0", _FORK_TAG)
    assert reading.declarations is None
    assert "exited 1" in reading.error and "No disc in drive" in reading.error


def test_a_missing_binary_is_an_error_not_a_raise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*_a: Any, **_k: Any) -> tuple[int, str]:
        raise RipError("cyanrip binary not found at /x")

    monkeypatch.setattr(drive_declarations_probe, "run_capture", broken)
    reading = drive_declarations_probe.probe("/x", "/dev/sr0", _FORK_TAG)
    assert reading.declarations is None and "not found" in reading.error


def test_set_up_drives_cancel_reaches_the_declarations_probe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Skip check and closing the window kill this child too (rule 9)."""
    cancelled: list[str] = []

    class _Slot:
        def cancel(self) -> None:
            cancelled.append("declarations")

    monkeypatch.setattr(rip_backend, "DECLARATIONS_PROBE", _Slot())
    CyanripImpl(binary_path="cyanrip").cancel_setup()
    assert cancelled == ["declarations"]


# --- The worker -------------------------------------------------------------------


class _DeclaringBackend(_CacheBackend):
    """Measures the cache and answers the declarations probe at once."""

    def __init__(self, reading: DeclarationsReading | None = None) -> None:
        super().__init__(verdict=True)
        self.probed: list[str] = []
        self._reading = reading or DeclarationsReading(
            drive_declarations.from_probe(
                _OUTPUT, _record(0x01), read_at="t", probe="p"
            ),
            "0012abcd-00aa00aa-aabbccdd",
        )

    def read_drive_declarations(self, device: str) -> DeclarationsReading:
        self.probed.append(device)
        return self._reading


def _run(worker: DriveSetupWorker) -> DriveSetupResult:
    got: list[DriveSetupResult] = []
    worker.finished.connect(got.append)
    worker.run()
    return got[0]


def test_the_worker_reads_the_declarations_only_when_asked(qapp: QApplication) -> None:
    backend = _DeclaringBackend()
    result = _run(DriveSetupWorker(backend, "/dev/sr0", cache=True))
    assert backend.probed == [] and result.declarations is None

    result = _run(DriveSetupWorker(backend, "/dev/sr0", cache=False, declarations=True))
    assert backend.probed == ["/dev/sr0"]
    assert result.declarations is not None and result.ok
    assert result.disc_accuraterip_id == "0012abcd-00aa00aa-aabbccdd"


def test_a_failed_declarations_probe_is_said_and_is_an_issue(
    qapp: QApplication,
) -> None:
    backend = _DeclaringBackend(DeclarationsReading(error="cyanrip -I exited 1"))
    result = _run(DriveSetupWorker(backend, "/dev/sr0", cache=False, declarations=True))
    assert result.declarations is None
    assert result.declarations_error == "cyanrip -I exited 1"
    assert not result.ok


def test_a_backend_without_the_probe_is_not_attempted(qapp: QApplication) -> None:
    result = _run(DriveSetupWorker(_CacheBackend(), "/dev/sr0", declarations=True))
    assert result.declarations is None and result.declarations_error is None
    assert result.ok


# --- The dialog and the window ---------------------------------------------------


def test_declarations_alone_are_due_by_themselves() -> None:
    decision = decide_auto_check(
        can_analyze=True,
        verdict=MEASURED,
        audio_disc_present=True,
        drive_busy=False,
        already_attempted=False,
        declarations_due=True,
    )
    assert decision.action == START
    assert decision.message.startswith("ⓘ") and "a few seconds" in decision.message


@pytest.fixture()
def dialogs(qapp: QApplication) -> Generator[Callable[..., DriveSetupDialog]]:
    made: list[DriveSetupDialog] = []

    def factory(backend: rip_backend.RipBackend, **kwargs: Any) -> DriveSetupDialog:
        dialog = DriveSetupDialog(backend, "/dev/sr0", **kwargs)
        made.append(dialog)
        return dialog

    yield factory
    for dialog in made:
        dialog.reject()
        dialog.deleteLater()


def test_the_window_reads_the_declarations_once_by_itself(
    dialogs: Callable[..., DriveSetupDialog], process_until: Any
) -> None:
    """A drive with a cache verdict but no declarations: they are read on show,
    without the minutes-long cache check, and the window says so."""
    backend = _DeclaringBackend()
    dialog = dialogs(
        backend,
        cache_verdict=MEASURED,
        audio_disc_present=True,
        offset_saved=True,
        declarations_saved=False,
    )
    recorded: list[DriveSetupResult] = []
    dialog.detection_recorded.connect(recorded.append)
    dialog.show()
    assert process_until(lambda: bool(recorded), timeout=5.0)
    assert backend.probed == ["/dev/sr0"]
    assert backend.devices == [], "the cache check was not due"
    assert recorded[0].declarations is not None
    assert process_until(lambda: dialog._thread is None, timeout=5.0)
    text = dialog._results_label.toPlainText()
    assert "✓ Drive declarations read and saved" in text and "Tray lock" in text


def test_saved_declarations_are_not_read_again(
    dialogs: Callable[..., DriveSetupDialog], process_until: Any
) -> None:
    backend = _DeclaringBackend()
    dialog = dialogs(
        backend,
        cache_verdict=MEASURED,
        audio_disc_present=True,
        offset_saved=True,
        declarations_saved=True,
    )
    dialog.show()
    process_until(lambda: False, timeout=0.3)
    assert backend.probed == []


@pytest.fixture()
def window(qapp: QApplication, monkeypatch: pytest.MonkeyPatch) -> Generator[Any]:
    made = _make_window(qapp)
    _pin_pioneer(made, monkeypatch)
    yield made
    stop_window_threads(made)
    made.deleteLater()


def test_the_window_saves_the_declarations_to_the_drives_profile(window: Any) -> None:
    declared = drive_declarations.from_probe(
        _OUTPUT, _record(0x03), read_at="t", probe="p"
    )
    window._on_detection_recorded(DriveSetupResult(declarations=declared))
    profile = window._drive_profiles.get(_PIONEER_FP)
    assert profile is not None and profile.declared == declared
    # Saved to disk, not only held: a reload finds it.
    reloaded = DriveProfileStore.load().get(_PIONEER_FP)
    assert reloaded is not None and reloaded.declared == declared
    # A later fact about the drive keeps it.
    window._record_drive_fact(_PIONEER)
    kept = window._drive_profiles.get(_PIONEER_FP)
    assert kept is not None and kept.declared == declared


def test_the_window_tells_the_dialog_whether_declarations_are_saved(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    built: list[_RecordingDialog] = []

    def make(*a: Any, **k: Any) -> _RecordingDialog:
        dialog = _RecordingDialog(*a, **k)
        dialog.window = window  # type: ignore[attr-defined]
        built.append(dialog)
        return dialog

    monkeypatch.setattr("platterpus.ui.main_window_drive.DriveSetupDialog", make)
    monkeypatch.setattr(window._drive_picker, "current_device", lambda: "/dev/sr0")
    window._on_drive_setup()
    assert built[0].kwargs["declarations_saved"] is False
    window._record_drive_fact(_PIONEER, declarations=DriveDeclarations(read_at="t"))
    window._on_drive_setup()
    assert built[1].kwargs["declarations_saved"] is True
