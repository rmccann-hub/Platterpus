"""cyanrip's whole ``--diagnostics`` record in the report, and ``encode_failures`` (R160).

What is pinned, each against the fork's own record or a copy changed in one place:

* the record is embedded **whole**: every key, value and their order, read back
  out of a WRITTEN report equal to the file's own JSON, with the file's SHA-256
  and size beside it;
* a record that cannot be embedded without rewriting it (``NaN``), or is not a
  cyanrip record, or is over the bound, says why and embeds nothing;
* ``encode_failures`` is read per track, compared with the log's
  ``Encoder errors:`` count, tri-state, and raises an issue only when the two
  disagree or the record is the only witness;
* the reader never raises (a ``hypothesis`` property, CLAUDE.md's rule for parsers
  of external output).

Text only; no audio (Critical rule 8).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Final

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus import record_embed
from platterpus.parsers.rip_log import RipLog, TrackResult
from platterpus.record_embed import (
    DESCRIBES_ALBUM,
    DESCRIBES_SECURING,
    STATE_ABSENT,
    STATE_EMBEDDED,
    STATE_NOT_REQUESTED,
    STATE_TOO_LARGE,
    STATE_UNREADABLE,
    STATE_UNRECOGNISED,
    EmbeddedRecord,
    parse_embedded,
    read_embedded,
)
from platterpus.record_encode_failures import (
    ENCODE_NOT_DETERMINED,
    ENCODE_NOT_PRESENT,
    ENCODE_READ,
    encode_failures_block,
)
from platterpus.rip_report import build_report, write_report

#: `.35`'s golden record, byte for byte from the fork's `platterpus-fork` at
#: `5ff89ffa` (see `tests/test_round42_dot35_lines.py`). Its three rows each carry
#: `"encode_failures":0`, which is `cyanrip@ce0be45:src/diagnostics.c:842`'s form.
_GOLDEN: Final[Path] = (
    Path(__file__).parent / "fixtures" / "cyanrip_fork_diagnostics14_golden_dot35.json"
)


def _golden_bytes() -> bytes:
    return _GOLDEN.read_bytes()


def _with_failures(failures: dict[int, object]) -> bytes:
    """The golden record with the named rows' `encode_failures` replaced."""
    data = json.loads(_golden_bytes())
    rows = data["rip"]["track_state"]
    assert [r["encode_failures"] for r in rows] == [0, 0, 0], "fixture changed"
    for row in rows:
        if row["number"] in failures:
            value = failures[row["number"]]
            if value is _DROP:
                del row["encode_failures"]
            else:
                row["encode_failures"] = value
    return json.dumps(data).encode()


_DROP: Final[object] = object()


def _album(data: bytes) -> EmbeddedRecord:
    return parse_embedded(data, describes=DESCRIBES_ALBUM, file="x.json")


def _log(*, encoder_failed_tracks: int | None = 0) -> RipLog:
    return RipLog(
        tracks=tuple(TrackResult(number=n, copy_crc="AA") for n in (1, 2, 3)),
        encoder_failed_tracks=encoder_failed_tracks,
    )


def _codes(report: dict) -> list[str]:
    return [str(i.get("code")) for i in report.get("issues") or []]


# --- the record, whole ----------------------------------------------------------


def test_the_golden_record_is_embedded_whole_with_its_files_digest() -> None:
    data = _golden_bytes()
    record = _album(data)
    assert record.state == STATE_EMBEDDED and record.detail == ""
    assert record.value == json.loads(data)
    # Order kept too: a reader diffing two records sees the fork's order.
    assert list(record.value or {}) == list(json.loads(data))
    assert record.sha256 == hashlib.sha256(data).hexdigest()
    assert record.size == len(data) and record.utf8_valid is True
    assert record.schema == "cyanrip-diagnostics/14"


def test_a_written_report_carries_the_record_as_the_file_holds_it(
    tmp_path: Path,
) -> None:
    """Read back off disk, as a reader opens it: equal to the record's own JSON,
    for the album pass and the securing pass each, and serialised among the bulk
    blocks, after `tracks`."""
    album_bytes = _golden_bytes()
    securing_bytes = _with_failures({2: 1})
    records = (
        _album(album_bytes),
        parse_embedded(securing_bytes, describes=DESCRIBES_SECURING, file="s.json"),
    )
    folder = tmp_path / "Artist" / "Album"
    folder.mkdir(parents=True)
    written = write_report(_log(), folder / "rip.log", ripper_diagnostics=records)
    assert written is not None
    report = json.loads(written.read_text(encoding="utf-8"))
    block = report["ripper_diagnostics"]
    assert block["note"] == record_embed.RELY_ON
    album, securing = block["records"]
    assert album["describes"] == "album pass" and album["state"] == "embedded"
    assert album["record"] == json.loads(album_bytes)
    assert list(album["record"]) == list(json.loads(album_bytes))
    assert album["sha256"] == hashlib.sha256(album_bytes).hexdigest()
    assert album["bytes"] == len(album_bytes) and album["file"] == "x.json"
    assert securing["describes"] == "securing pass"
    assert securing["record"] == json.loads(securing_bytes)
    keys = list(report)
    assert keys.index("tracks") < keys.index("ripper_diagnostics")
    assert keys.index("ripper_diagnostics") < keys.index("debug")


def test_no_reading_handed_over_is_null_and_a_pass_that_named_none_says_so() -> None:
    assert build_report(_log())["ripper_diagnostics"] is None
    unnamed = read_embedded(None, describes=DESCRIBES_ALBUM)
    block = build_report(_log(), ripper_diagnostics=(unnamed,))["ripper_diagnostics"]
    assert block["records"][0]["state"] == STATE_NOT_REQUESTED
    assert block["records"][0]["record"] is None


@pytest.mark.parametrize(
    ("data", "state", "words"),
    [
        (b'{"schema": "cyanrip-diagnostics/14", "x": NaN}', STATE_UNREADABLE, "NaN"),
        (b'{"schema": "cyanrip-diagnostics/14", "x": Infinity}', STATE_UNREADABLE,
         "Infinity"),
        (b'{"schema": "cyanrip-diagnostics/14", "x": ', STATE_UNREADABLE,
         "not valid JSON"),
        (b"[1, 2]", STATE_UNRECOGNISED, "not a JSON object"),
        (b'{"schema": "otherripper/1"}', STATE_UNRECOGNISED, "cyanrip-diagnostics/"),
    ],
)  # fmt: skip
def test_a_record_that_cannot_be_kept_whole_embeds_nothing_and_says_why(
    data: bytes, state: str, words: str
) -> None:
    record = _album(data)
    assert record.state == state and record.value is None
    assert words in record.detail
    # The file is still named, sized and digested, so a reader can find it.
    assert record.sha256 == hashlib.sha256(data).hexdigest()


def test_bytes_that_are_not_utf8_are_said_and_the_record_still_embeds() -> None:
    data = b'{"schema": "cyanrip-diagnostics/14", "path": "caf\xe9"}'
    record = _album(data)
    assert record.state == STATE_EMBEDDED and record.utf8_valid is False
    assert record.value is not None and record.value["path"] == "caf�"


def test_a_repeated_key_is_said_not_hidden() -> None:
    data = b'{"schema": "cyanrip-diagnostics/14", "a": 1, "a": 2}'
    record = _album(data)
    assert record.state == STATE_EMBEDDED
    assert record.value is not None and record.value["a"] == 2
    assert "repeats 1 key(s) (a)" in record.detail


def test_reading_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "cyanrip-diagnostics-20261203T000000Z.json"
    assert read_embedded(path, describes=DESCRIBES_ALBUM).state == STATE_ABSENT
    path.write_bytes(_golden_bytes())
    read = read_embedded(path, describes=DESCRIBES_ALBUM)
    assert read.state == STATE_EMBEDDED and read.file == path.name
    monkeypatch.setattr(record_embed, "MAX_EMBED_BYTES", 100)
    big = read_embedded(path, describes=DESCRIBES_ALBUM)
    assert big.state == STATE_TOO_LARGE and big.value is None
    assert big.size == len(_golden_bytes())


# --- encode_failures ------------------------------------------------------------


def test_the_golden_records_zeros_agree_with_a_log_that_says_none() -> None:
    report = build_report(_log(), ripper_diagnostics=(_album(_golden_bytes()),))
    block = report["rip"]["encode_failures"]
    assert block["state"] == ENCODE_READ
    assert block["tracks"] == [{"track": n, "encode_failures": 0} for n in (1, 2, 3)]
    assert block["tracks_failed"] == 0 and block["agrees_with_log"] is True
    assert [t["encode_failures"] for t in report["tracks"]] == [0, 0, 0]
    assert not {"encode_failures_disagree", "encode_failures_in_record"} & set(
        _codes(report)
    )


def test_a_failed_encoder_the_log_does_not_count_is_raised_as_a_disagreement() -> None:
    record = _album(_with_failures({2: 2}))
    report = build_report(_log(encoder_failed_tracks=0), ripper_diagnostics=(record,))
    block = report["rip"]["encode_failures"]
    assert block["tracks_failed"] == 1 and block["failures_total"] == 2
    assert block["agrees_with_log"] is False
    assert report["tracks"][1]["encode_failures"] == 2
    assert "encode_failures_disagree" in _codes(report)
    assert "track 2" in block["sentence"] and "does not agree" in block["sentence"]


def test_a_log_with_no_count_leaves_the_record_the_only_witness() -> None:
    record = _album(_with_failures({3: 1}))
    report = build_report(
        _log(encoder_failed_tracks=None), ripper_diagnostics=(record,)
    )
    assert report["rip"]["encode_failures"]["agrees_with_log"] is None
    assert "encode_failures_in_record" in _codes(report)
    assert "encode_failures_disagree" not in _codes(report)


def test_an_older_record_and_no_record_are_never_zero() -> None:
    old = _album(_with_failures({1: _DROP, 2: _DROP, 3: _DROP}))
    report = build_report(_log(), ripper_diagnostics=(old,))
    assert report["rip"]["encode_failures"]["state"] == ENCODE_NOT_PRESENT
    assert [t["encode_failures"] for t in report["tracks"]] == [None, None, None]

    none = build_report(_log())
    block = none["rip"]["encode_failures"]
    assert block["state"] == ENCODE_NOT_DETERMINED
    assert block["tracks_failed"] is None and block["agrees_with_log"] is None
    assert [t["encode_failures"] for t in none["tracks"]] == [None, None, None]


def test_a_row_without_a_count_makes_the_total_a_floor_not_a_claim() -> None:
    record = _album(_with_failures({2: _DROP}))
    block = encode_failures_block((record,), log_failed_tracks=0)
    assert block["state"] == ENCODE_READ
    assert block["tracks_failed"] is None and block["agrees_with_log"] is None
    assert {"track": 2, "encode_failures": None} in block["tracks"]
    assert "carries no count" in block["sentence"]


# --- never raises ---------------------------------------------------------------

_JSON: Final = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=8),
    lambda inner: (
        st.lists(inner, max_size=4)
        | st.dictionaries(st.text(max_size=8), inner, max_size=4)
    ),
    max_leaves=20,
)


@settings(max_examples=200, deadline=None)
@given(st.binary(max_size=300))
def test_parsing_any_bytes_never_raises(data: bytes) -> None:
    record = _album(data)
    assert record.state in {STATE_EMBEDDED, STATE_UNREADABLE, STATE_UNRECOGNISED}
    encode_failures_block((record,), log_failed_tracks=None)


@settings(max_examples=200, deadline=None)
@given(_JSON)
def test_any_json_shaped_record_never_raises(rip: object) -> None:
    data = json.dumps({"schema": "cyanrip-diagnostics/14", "rip": rip}).encode()
    record = _album(data)
    assert record.state == STATE_EMBEDDED
    block = encode_failures_block((record,), log_failed_tracks=1)
    assert block["state"] in {ENCODE_READ, ENCODE_NOT_PRESENT}
