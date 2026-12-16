"""A CTDB submission, built as CUETools builds it (TASKS R43). Nothing here sends.

The fields, their order and their encodings are CUETools'
(``gchudov/cuetools.net@f2ec33486c23:CUETools.CTDB/CUEToolsDB.cs:379-400``); the
body is its upload helper's (``UploadHelper/HttpUploadHelper.cs:34-111``,
``MimePart.cs:30-48``). Where a value can be checked against a committed record
it is: entry 32115 of the reference disc's real CTDB answer
(``tests/fixtures/ctdb_lookup_police_classics.xml``), whose ``trackcrcs`` and
``syndrome`` attributes are written in the very encodings a confirmation sends.
"""

from __future__ import annotations

import base64
import email.parser
import email.policy
import struct
from pathlib import Path
from typing import Final

import pytest

from platterpus.adapters.ctdb_client import CtdbEntry, parse_lookup_response
from platterpus.ctdb import submission as submission_mod
from platterpus.ctdb.submission import (
    Submission,
    check,
    form_fields,
    multipart_body,
    signed32,
)
from platterpus.ctdb_user_id import new_user_id

_FIXTURES: Final[Path] = Path(__file__).parent / "fixtures"
_TOC: Final[str] = (
    "0:14487:28067:49920:72570:90642:109175:128757:145662:159237:178332:200862:"
    "224510:246527:268707"
)
_USER: Final[str] = "A" * 43


def _entry_32115() -> CtdbEntry:
    lookup = parse_lookup_response(
        (_FIXTURES / "ctdb_lookup_police_classics.xml").read_bytes()
    )
    (entry,) = [e for e in lookup.entries if e.entry_id == "32115"]
    return entry


def _confirmation(**fields: object) -> Submission:
    """A confirmation of 32115 as a rip that matches it exactly would build it."""
    entry = _entry_32115()
    assert entry.crc is not None
    values: dict[str, object] = {
        "toc": _TOC,
        "crc32": entry.crc,
        "track_crcs": entry.track_crcs,
        "syndromes": entry.syndrome,
        "max_id": 8572319,
        "quality": 100,
        "user_id": _USER,
        "confirm_id": "32115",
        "drive_name": "PIONEER  - BD-RW   BDR-209D",
        "artist": "The Police",
        "title": "Every Breath You Take: The Classics",
    }
    values.update(fields)
    return Submission(**values)  # type: ignore[arg-type]  # the test's own overrides, typed by Submission


# --- the fields ---------------------------------------------------------------------


def test_a_confirmations_fields_are_cuetools_in_cuetools_order() -> None:
    names = [name for name, _value in form_fields(_confirmation())]
    assert names == [
        "parity",
        "syndrome",
        "confirmid",
        "ctdb",
        "npar",
        "maxid",
        "toc",
        "crc32",
        "trackcrcs",
        "confidence",
        "userid",
        "quality",
        "drivename",
        "artist",
        "title",
    ]


def test_a_new_entry_has_no_confirmid_and_an_empty_text_is_left_out() -> None:
    """``if (… != "") form.Add(…)`` for the four texts (``CUEToolsDB.cs:397-400``)."""
    names = [n for n, _ in form_fields(_confirmation(confirm_id=None, drive_name=""))]
    assert "confirmid" not in names and "drivename" not in names
    assert names[:2] == ["parity", "syndrome"]


def test_the_second_post_starts_with_parityfile_and_carries_the_file() -> None:
    record = bytes(16 * 11760 * 2)
    fields = form_fields(_confirmation(parity_file=record))
    assert fields[0] == ("parityfile", "1")
    body, _type = multipart_body(_confirmation(parity_file=record))
    assert (
        b'name="parityfile"; filename="data.bin"\r\n'
        b"Content-Type: application/octet-stream\r\n\r\n" + record + b"\r\n--"
    ) in body


def test_the_values_are_written_as_ctdb_itself_writes_them() -> None:
    """A confirmation of a rip equal to 32115 sends exactly the entry's own
    ``trackcrcs`` and ``syndrome`` text: the server compares both
    (``submit2.php:139-147``), so one encoding slip is a refused confirmation."""
    xml = (_FIXTURES / "ctdb_lookup_police_classics.xml").read_text(encoding="utf-8")
    line = next(row for row in xml.splitlines() if 'id="32115"' in row)
    fields = dict(form_fields(_confirmation()))
    assert f'trackcrcs="{fields["trackcrcs"]}"' in line
    assert f'syndrome="{fields["syndrome"]}"' in line
    assert fields["crc32"] == str(0x5092E94B)
    assert fields["npar"] == "16"
    assert fields["parity"] == "mqsC0EWeKyMa4BDljeNiig=="
    assert (fields["ctdb"], fields["confidence"], fields["quality"]) == (
        "2",
        "1",
        "100",
    )


def test_crc32_is_csharps_signed_int() -> None:
    """``((int)verify.AR.CTDBCRC(offset)).ToString()`` (``CUEToolsDB.cs:392``)."""
    assert signed32(0x5092E94B) == 1351805259
    assert signed32(0xEB857893) == 0xEB857893 - 2**32 < 0
    assert dict(form_fields(_confirmation(crc32=0xEB857893)))["crc32"] == "-343574381"


# --- the body -------------------------------------------------------------------------


def test_the_body_is_well_formed_multipart_holding_every_field() -> None:
    """Read back with the standard library's MIME parser, not with our own code."""
    sub = _confirmation()
    body, content_type = multipart_body(sub)
    message = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(
        f"Content-Type: {content_type}\r\n\r\n".encode() + body
    )
    parts = [
        (part.get_param("name", header="content-disposition"), part.get_content())
        for part in message.iter_parts()
    ]
    assert parts == list(form_fields(sub))


def test_the_body_is_cuetools_byte_layout() -> None:
    body, content_type = multipart_body(_confirmation())
    boundary = content_type.split("boundary=", 1)[1]
    assert boundary.startswith("----------") and len(boundary) == 26
    assert body.startswith(
        f'--{boundary}\r\nContent-Disposition: form-data; name="parity"\r\n\r\n'
        "mqsC0EWeKyMa4BDljeNiig==\r\n".encode()
    )
    assert body.endswith(f"--{boundary}--\r\n".encode())


def test_the_same_submission_is_the_same_bytes_and_another_is_not() -> None:
    """R43's acceptance step 3 compares two runs' submissions: a clock-made
    boundary, as CUETools uses, would differ every time."""
    one, _ = multipart_body(_confirmation())
    assert multipart_body(_confirmation())[0] == one
    assert multipart_body(_confirmation(quality=99))[0] != one


def test_a_body_that_would_hold_its_own_boundary_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(submission_mod, "boundary_for", lambda *_a: "The Police")
    with pytest.raises(ValueError, match="its own boundary"):
        multipart_body(_confirmation())


def test_utf8_titles_are_sent_as_utf8() -> None:
    body, _ = multipart_body(_confirmation(title="Ça va: “Synchronicity”"))
    assert "Ça va: “Synchronicity”".encode() in body


# --- the contract, range and character set ------------------------------------------


@pytest.mark.parametrize(
    ("fields", "says"),
    [
        ({"toc": "0:abc"}, "TOC"),
        ({"toc": "12345"}, "TOC"),
        ({"crc32": 2**32}, "disc CRC"),
        ({"crc32": -1}, "disc CRC"),
        ({"track_crcs": ()}, "track CRCs"),
        ({"track_crcs": (1, 2**32)}, "track CRCs"),
        ({"syndromes": (1, 2, 3)}, "syndromes"),
        ({"syndromes": (0x10000,) * 16}, "syndromes"),
        ({"max_id": -1}, "maxid"),
        ({"confirm_id": "32115; drop"}, "confirmid"),
        ({"quality": 101}, "quality"),
        ({"quality": True}, "quality"),
        ({"user_id": "machine-hash"}, "user ID"),
        ({"artist": "The\nPolice"}, "artist"),
        ({"title": "x" * 301}, "title"),
        ({"drive_name": " PIONEER"}, "drive_name"),
        ({"parity_file": b"\0" * 10}, "parity file"),
    ],
)
def test_each_broken_value_is_named_and_nothing_is_built(
    fields: dict[str, object], says: str
) -> None:
    sub = _confirmation(**fields)
    problems = check(sub)
    assert any(says in p for p in problems), problems
    with pytest.raises(ValueError, match=says):
        form_fields(sub)


def test_a_good_submission_has_no_problem() -> None:
    assert check(_confirmation()) == []
    assert check(_confirmation(user_id=new_user_id(), confirm_id=None)) == []


def test_the_syndrome_field_is_the_columns_little_endian_words() -> None:
    fields = dict(form_fields(_confirmation(syndromes=tuple(range(1, 9)))))
    assert base64.b64decode(fields["syndrome"]) == struct.pack("<8H", *range(1, 9))
    assert fields["npar"] == "8"
