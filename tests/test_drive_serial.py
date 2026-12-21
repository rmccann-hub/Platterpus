"""A drive's serial number is hidden in what is sent or filed (TASKS R407, KDD-53).

The owner's word of 2026-12-21: *"Hide it from now on."* cyanrip's
``--diagnostics`` record keeps the drive's GET CONFIGURATION reply raw, and its
feature 0108h is the drive's serial. These tests hold four promises:

* the reader finds the serial, and the masker changes ONLY its bytes, so the
  reply keeps its length and every feature still parses;
* the same serial elsewhere in the text, as hex in either case or as text, is
  masked too, each occurrence counted, and nothing that merely resembles it is;
* every route that sends or files a record masks it: the report bundle (with a
  count in its manifest, and a signed log that the mask broke said to be one),
  Copy diagnostics, and our own evidence filing tool;
* the user's own files keep the raw record.

The serial here is made up. A real drive's serial is never written into a test.
"""

from __future__ import annotations

import hashlib
import json
import sys
import tarfile
from pathlib import Path
from typing import Final

from hypothesis import given
from hypothesis import strategies as st

from platterpus import diagnostics, drive_serial
from platterpus.bundle_integrity import DRIVE_SERIALS_HEADING
from platterpus.drive_declared_pages import features
from platterpus.drive_serial import (
    mask_configuration,
    mask_serials,
    serial_from_configuration,
)
from platterpus.evidence_bundle import build_bundle
from platterpus.export_redaction import redact_member
from platterpus.paste_redaction import privacy_lines, redact_for_paste

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import evidence_file  # a script, reached through sys.path above

#: A made-up serial, twelve characters like the reference drive's.
SERIAL: Final[bytes] = b"PTS0001X42QZ"
#: Profile List (current CD-ROM), Core, Morphing: the features before 0108h.
_BEFORE: Final[tuple[tuple[int, bytes], ...]] = (
    (0x0000, b"\x00\x08\x01\x00"),
    (0x0001, b"\x00\x00\x00\x03"),
    (0x0002, b"\x02\x00\x00\x00"),
)
#: Disc Control Blocks (010Ah): a feature after 0108h, so the walk passes it.
_AFTER: Final[tuple[tuple[int, bytes], ...]] = ((0x010A, b"\x00" * 4),)


def _reply(
    serial: bytes | None = SERIAL,
    *,
    before: tuple[tuple[int, bytes], ...] = _BEFORE,
    after: tuple[tuple[int, bytes], ...] = _AFTER,
) -> bytes:
    """A GET CONFIGURATION reply in MMC's shape, with 0108h when ``serial`` is given."""
    listed = [
        *before,
        *([(drive_serial.SERIAL_FEATURE, serial)] if serial is not None else []),
        *after,
    ]
    body = b"".join(
        code.to_bytes(2, "big") + b"\x03" + bytes([len(data)]) + data
        for code, data in listed
    )
    return (4 + len(body)).to_bytes(4, "big") + b"\x00\x00\x00\x08" + body


def _record(reply: bytes | None = None, *, lower: bool = False, note: str = "") -> str:
    """A ``-j`` record's drive declarations, with the serial in INQUIRY too."""
    configuration = (reply if reply is not None else _reply()).hex()
    # INQUIRY: vendor, product, revision, then 20 vendor-specific bytes that
    # carry the serial again, as some drives' do.
    inquiry = (
        b"\x05\x80\x05\x32\x5b\x00\x00\x00PIONEER BD-RW   BDR-209D1.51"
        + SERIAL
        + b"\x00" * 8
    ).hex()
    if not lower:
        configuration, inquiry = configuration.upper(), inquiry.upper()
    record = {
        "schema": "cyanrip-diagnostics/1x",
        "note": note,
        "drive_declared": {
            "inquiry": {"answered": True, "bytes": inquiry},
            "configuration": {
                "answered": True,
                "length": len(configuration) // 2,
                "truncated": False,
                "bytes": configuration,
            },
        },
    }
    return json.dumps(record, indent=2)


def _forms(serial: bytes = SERIAL) -> list[str]:
    """Every spelling of ``serial`` a search for it must not find."""
    return [serial.hex(), serial.hex().upper(), serial.decode("ascii")]


def _absent(text: str, serial: bytes = SERIAL) -> bool:
    low = text.lower()
    return not any(form.lower() in low for form in _forms(serial))


# --- the reader and the reply's masker ------------------------------------------


def test_the_serial_is_read_from_feature_0108h_in_bytes_or_hex_of_either_case() -> None:
    reply = _reply()
    assert serial_from_configuration(reply) == SERIAL
    assert serial_from_configuration(reply.hex()) == SERIAL
    assert serial_from_configuration(reply.hex().upper()) == SERIAL


def test_no_serial_is_read_where_the_reply_has_none() -> None:
    """Absent, zero-length, odd or not hex at all: None, never an exception."""
    assert serial_from_configuration(_reply(None)) is None
    assert serial_from_configuration(_reply(b"")) is None
    assert serial_from_configuration(_reply().hex()[:-1]) is None  # odd hex
    assert serial_from_configuration("not hex") is None
    assert serial_from_configuration(None) is None
    assert serial_from_configuration(b"\x00" * 8) is None


def test_a_reply_cut_inside_the_serial_gives_and_masks_what_it_holds() -> None:
    """A truncated reply keeps what the drive sent of 0108h, and that is masked."""
    reply = _reply()
    cut = reply[: reply.index(SERIAL) + 5]
    assert serial_from_configuration(cut) == SERIAL[:5]
    assert mask_configuration(cut) == cut[:-5] + b"*****"


def test_masking_a_reply_changes_only_the_serials_bytes() -> None:
    """Same length, same features, and the only bytes that differ are the serial's."""
    reply = _reply()
    masked = mask_configuration(reply)
    assert len(masked) == len(reply)
    assert features(masked) == features(reply)
    differ = [i for i, (a, b) in enumerate(zip(reply, masked, strict=True)) if a != b]
    at = reply.index(SERIAL)
    assert differ == list(range(at, at + len(SERIAL)))
    assert masked[at : at + len(SERIAL)] == b"*" * len(SERIAL)
    assert serial_from_configuration(masked) == b"*" * len(SERIAL)


def test_a_reply_without_a_serial_is_returned_as_it_came() -> None:
    for reply in (_reply(None), _reply(b""), b"", b"\x00\x01"):
        assert mask_configuration(reply) == reply


# --- the serial wherever a text carries it --------------------------------------


def test_a_record_is_masked_in_the_reply_in_inquiry_and_as_text() -> None:
    """The reply's serial, INQUIRY's copy as hex, and the serial named in text:
    three occurrences, each counted; the record still parses and its reply still
    has every feature it had."""
    text = _record(note=f"drive {SERIAL.decode()} on the rig")
    done = mask_serials(text)
    assert done.examined and done.count == 3 and done.serials == 1
    assert _absent(done.text)
    assert len(done.text) == len(text)
    parsed = json.loads(done.text)
    reply = bytes.fromhex(parsed["drive_declared"]["configuration"]["bytes"])
    assert features(reply) == features(_reply())
    assert "2A" * len(SERIAL) in parsed["drive_declared"]["configuration"]["bytes"]
    assert parsed["note"] == f"drive {'*' * len(SERIAL)} on the rig"


def test_lower_case_hex_is_masked_in_lower_case() -> None:
    done = mask_serials(_record(lower=True))
    assert done.count == 2 and _absent(done.text)
    assert "2a" * len(SERIAL) in done.text and "2A" not in done.text


def test_every_occurrence_counts_and_a_longer_word_is_left_alone() -> None:
    """Twice as text: two. Inside a longer word it is another word, and the hex
    one digit off a byte boundary is other bytes: neither is touched."""
    word = SERIAL.decode()
    tail = f"\n{word} and {word.lower()}; X{word}Y; 0{SERIAL.hex()}0\n"
    done = mask_serials(_record() + tail)
    assert done.count == 2 + 2
    assert f"X{word}Y" in done.text
    assert f"0{SERIAL.hex()}0" in done.text


def test_masking_twice_changes_nothing_the_second_time() -> None:
    once = mask_serials(_record(note=SERIAL.decode()))
    again = mask_serials(once.text)
    assert again.text == once.text and again.count == 0


def test_a_short_or_blank_serial_is_masked_in_its_reply_only() -> None:
    """A search for ``0000`` would rewrite unrelated evidence: the reply is masked
    and counted, and ``0000`` elsewhere is left alone."""
    done = mask_serials(_record(_reply(b"0000"), note="CRC 00000000, 0000 sectors"))
    assert done.count == 1
    assert '"note": "CRC 00000000, 0000 sectors"' in done.text
    assert (
        serial_from_configuration(
            json.loads(done.text)["drive_declared"]["configuration"]["bytes"]
        )
        == b"****"
    )


def test_an_unlabelled_reply_needs_mmcs_shape_and_a_labelled_one_does_not() -> None:
    """Outside a ``"configuration"`` key a hex run is a reply only with MMC's
    shape, so a hash is never one; inside the key, a drive that lists its
    features out of order is still read."""
    log_line = f"GET CONFIGURATION: {_reply().hex()}\n"
    assert mask_serials(log_line).count == 1
    sha = hashlib.sha256(SERIAL).hexdigest()
    assert mask_serials(f"{sha}  album/x.log\n").count == 0
    jumbled = _reply(before=(_BEFORE[1], _BEFORE[0], _BEFORE[2]))
    assert mask_serials(f"reply {jumbled.hex()}\n").count == 0
    assert mask_serials(_record(jumbled)).count == 2


def test_a_known_serial_is_masked_with_no_reply_beside_it() -> None:
    """A drive profile's key carries its serial (``sn:<drive>:<serial>``)."""
    line = f"drive review postponed (sn:pioneerbdrwbdr209d:{SERIAL.decode()})\n"
    done = mask_serials(line, [SERIAL.decode().lower()])
    assert done.count == 1 and _absent(done.text)


def test_this_machines_drive_serials_come_from_the_drive_profiles() -> None:
    """The conftest points the profiles at a per-test file, so this is its own."""
    from platterpus.drive_profile_store import DriveProfileStore
    from platterpus.drive_profiles import DriveProfile

    assert drive_serial.this_machines_drive_serials() == []
    store = DriveProfileStore.load()
    store.upsert(DriveProfile("sn:x:y", "PIONEER", "BD-RW", serial=SERIAL.decode()))
    store.save()
    assert drive_serial.this_machines_drive_serials() == [SERIAL.decode()]


@given(st.text())
def test_masking_any_text_never_raises_and_keeps_its_length(text: str) -> None:
    done = mask_serials(text, ["PTS0001X42QZ"])
    assert done.examined and len(done.text) == len(text)


@given(st.text(alphabet='0123456789abcdefABCDEF"{}: \n0108'))
def test_masking_hex_shaped_text_never_raises(text: str) -> None:
    labelled = '"configuration": {"bytes": "' + text
    for candidate in (text, labelled):
        assert len(mask_serials(candidate).text) == len(candidate)


@given(st.binary(max_size=200))
def test_reading_or_masking_any_bytes_never_raises(reply: bytes) -> None:
    serial_from_configuration(reply)
    assert len(mask_configuration(reply)) == len(reply)


@given(st.from_regex(r"[A-Z]{2}[0-9]{4}[A-Z0-9]{0,14}", fullmatch=True))
def test_any_serial_a_record_declares_is_gone_after_masking(word: str) -> None:
    """Letters and digits both, so the serial is never a JSON key's word."""
    text = _record(_reply(word.encode()), note=f"serial {word.lower()}")
    parsed = json.loads(mask_serials(text).text)
    assert parsed["note"] == "serial " + "*" * len(word)
    masked = parsed["drive_declared"]["configuration"]["bytes"]
    assert serial_from_configuration(masked) == b"*" * len(word)


# --- every route that sends or files a record ------------------------------------


def _bundle_members(path: Path) -> dict[str, bytes]:
    with tarfile.open(path, "r:gz") as tar:
        out: dict[str, bytes] = {}
        for info in tar.getmembers():
            handle = tar.extractfile(info)
            if handle is not None:
                out[info.name] = handle.read()
        return out


def test_the_report_bundle_masks_the_record_and_counts_it(tmp_path: Path) -> None:
    """The record goes in masked, the manifest says ``drive serial: 1``, and the
    record on the user's machine keeps its raw reply."""
    record = tmp_path / "cyanrip-diagnostics-20261221T120000Z.json"
    record.write_text(_record(), encoding="utf-8")
    raw = record.read_bytes()
    logs = tmp_path / "logs"
    logs.mkdir()
    result = build_bundle(
        dest_dir=tmp_path / "out",
        stamp="20261221T120000Z",
        app_version="0.7.139",
        outcome="success",
        log_dir=logs,
        files={"ripperdiagnostics/record.json": record},
        homes=[],
        hosts=[],
        drive_report="",
    )
    assert result.path is not None, result.error
    members = _bundle_members(result.path)
    sent = members["ripperdiagnostics/record.json"].decode("utf-8")
    assert _absent(sent) and "2A" * len(SERIAL) in sent
    manifest = members["MANIFEST.txt"].decode("utf-8")
    assert DRIVE_SERIALS_HEADING in manifest
    assert "drive serial: 2 masked in 1 member(s)" in manifest, manifest
    assert hashlib.sha256(raw).hexdigest() in manifest
    assert record.read_bytes() == raw, "the user's own record was changed"


def test_a_signed_log_naming_the_serial_is_masked_and_said_to_fail(
    tmp_path: Path,
) -> None:
    """Privacy first, as the filing tool does for a home (R392): the serial goes,
    and the member is named as no longer passing its own check."""
    signed = (
        "cyanrip 0.9.4-rc2+platterpus.22 (platterpus-fork-g200530e)\n"
        f"Drive serial:   {SERIAL.decode()}\n"
        "Log FUN512: abcDEF012._\n"
    ).encode()
    done = redact_member(signed, serials=[SERIAL.decode()])
    assert done.serials_replaced == 1 and done.serial_broke_signature
    assert _absent(done.data.decode())
    assert "no longer passes that check" in done.kept_reason
    album = tmp_path / "album"
    album.mkdir()
    (album / "rip.log").write_bytes(signed)
    logs = tmp_path / "logs"
    logs.mkdir()
    result = build_bundle(
        dest_dir=tmp_path / "out",
        stamp="20261221T120000Z",
        app_version="0.7.139",
        outcome="success",
        album_dir=album,
        log_dir=logs,
        homes=[],
        hosts=[],
        drive_report="",
        serials=[SERIAL.decode()],
    )
    assert result.path is not None, result.error
    manifest = _bundle_members(result.path)["MANIFEST.txt"].decode("utf-8")
    row = next(
        line
        for line in manifest.splitlines()
        if line.startswith("  album/rip.log") and "masked" in line
    )
    assert "no longer passes its own check" in row, row


def test_copy_diagnostics_masks_the_serial_and_says_how_many() -> None:
    """Help → Report a problem → Copy diagnostics, read off the text it copies."""
    from platterpus.ui.dialogs.diagnostics_dialog import build_diagnostics_text

    diagnostics.clear()
    try:
        diagnostics.record_command_failure(
            "ripper.nonzero_exit", "cyanrip", ["cyanrip", "-I"], 1, _record()
        )
        text = build_diagnostics_text(homes=[], hosts=[])
    finally:
        diagnostics.clear()
    assert _absent(text)
    tail = text.split("--- Before you paste this ---", 1)[1]
    assert "2 drive serial number(s) with *" in tail, tail


def test_a_paste_masks_a_known_serial_and_the_count_is_said() -> None:
    done = redact_for_paste(
        f"profile sn:x:{SERIAL.decode()}\n",
        homes=[],
        hosts=[],
        serials=[SERIAL.decode()],
    )
    assert _absent(done.text) and done.serials == 1
    assert "1 drive serial number(s) with *" in "\n".join(privacy_lines(done))


def _rows(out: Path) -> dict[str, dict[str, str]]:
    import csv

    with (out.parent / f"{out.name}-FILING.tsv").open(encoding="utf-8") as fh:
        return {r["file"]: r for r in csv.DictReader(fh, delimiter="\t") if r["file"]}


def test_the_filing_tool_masks_a_serial_any_member_declares(tmp_path: Path) -> None:
    """Our own filings never carry it: the record is masked, and so is the serial
    in another member that has no reply of its own (declared across members)."""
    raw = tmp_path / "bundle"
    (raw / "ripperdiagnostics").mkdir(parents=True)
    record = "ripperdiagnostics/cyanrip-diagnostics-20261221T120000Z.json"
    (raw / record).write_text(_record(), encoding="utf-8")
    (raw / "DIAGNOSTICS.txt").write_text(f"drive {SERIAL.decode()}\n", encoding="utf-8")
    out = tmp_path / "staged"
    assert evidence_file.main(["stage", str(raw), str(out), "--prefix", "r"]) == 0
    for path in out.iterdir():
        assert _absent(path.read_text(encoding="utf-8")), path.name
    rows = _rows(out)
    assert rows["rjrecord20261221t120000z.json"]["serials"] == "2"
    assert rows["rdiagnostics.txt"]["serials"] == "1"


def test_a_signed_log_naming_the_serial_is_checked_then_masked_when_filed(
    tmp_path: Path,
) -> None:
    """R392's rule for a home, applied to the serial: verified as written, then
    masked, and the row says the copy no longer passes."""
    from platterpus import fun512

    golden = Path(__file__).parent / "fixtures" / "cyanrip_fork_golden_reference.log"
    data = golden.read_bytes()
    body = (
        data[: data.rfind(fun512.MARK)].replace(
            b"/home/user/cyanrip/build/src/cyanrip", b"/usr/local/bin/cyanrip"
        )
        + f"Drive serial: {SERIAL.decode()}\n".encode()
    )
    signed = body + fun512.MARK
    signed += fun512.fun512(hashlib.sha512(body).digest(), 0).encode("ascii") + b"\n"
    assert fun512.verify(signed) == fun512.VALID
    raw = tmp_path / "bundle"
    album = raw / "album" / "full acceptance (2026)"
    album.mkdir(parents=True)
    (album / "Album.log").write_bytes(signed)
    (raw / "ripperdiagnostics").mkdir()
    (
        raw / "ripperdiagnostics" / "cyanrip-diagnostics-20261221T120000Z.json"
    ).write_text(_record(), encoding="utf-8")
    out = tmp_path / "staged"
    assert evidence_file.main(["stage", str(raw), str(out), "--prefix", "r"]) == 0
    filed = (out / "rwholedisc.log").read_bytes()
    assert _absent(filed.decode("utf-8"))
    row = _rows(out)["rwholedisc.log"]
    assert row["verification"].startswith("cyanrip FUN512 valid; then 0 home")
    assert "1 drive serial replaced" in row["verification"]
    assert "no longer passes it" in row["verification"]
    assert row["sha256 before"] == hashlib.sha256(signed).hexdigest()
