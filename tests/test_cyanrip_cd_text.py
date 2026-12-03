"""cyanrip's ``CD-TEXT:`` lines read into a ``CdText`` (``parsers/cyanrip_cd_text.py``).

TASKS R206. The report below is reconstructed from the fork's format strings
(``cyanrip@ce0be45:src/cyanrip_log.c:53-88`` for the header and the aligned
fields, ``:1241-1244`` for a track's block, ``src/cyanrip_main.c:5420`` for the
``Track %i info:`` opener) and the values of its ``tests/fixtures/cdtext.toc``,
whose ``-I`` run the provider contract's section P2b describes (filed in
``docs/handshake/inbound/artifacts/round-43-lap-05-provider-contract-g93422c9.md``).
No drive here has read CD-TEXT from a pressed disc (the fork's HW-4).
"""

from __future__ import annotations

import logging

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus.parsers.cyanrip_cd_text import (
    CD_TEXT_NONE,
    CD_TEXT_NOT_PRESENT,
    CD_TEXT_PRESENT,
    CD_TEXT_UNRECOGNISED,
    KEYS,
    MAX_VALUE_CHARS,
    CdText,
    CdTextFields,
    parse_cd_text,
)
from platterpus.parsers.cyanrip_info import parse_cyanrip_info

#: An `-I -N` report of the fork's cdtext.toc, as its format strings print it.
INFO_WITH_CD_TEXT = """\
cyanrip 0.9.3.1+platterpus.37 (platterpus-fork)
Drive used:     none (disc image, read by libcdio's CDRDAO driver, revision 2.1.)
System device:  cdtext.toc
Offset:         +0 samples
Disc tracks:    2
DiscID:         pNtImOkdBm9RMBIalzx0w9cfsYY-
CDDB ID:        0b00ef02
Disc MCN:       none (libcdio returned none)
CD-TEXT:        present (unknown language, 5 disc fields, 2 of 2 tracks tagged)
    title:     Probe Disc Title
    performer: Probe Disc Performer
    message:   Probe disc message
    upc_ean:   0123456789012
    discid:    PROBE-DISCID
Encoder:        libavformat 60.16.100, libavcodec 60.31.102 (6.1.1)
Tracks:
Track 1 info:
  Preemphasis:   none detected

  Metadata:
    TRACKNUMBER: 1

  CD-TEXT:
    title:      Probe Track One
    performer:  Probe Artist One
    songwriter: Probe Writer One
    composer:   Probe Composer One
    arranger:   Probe Arranger One

  Paranoia status counts:
    none
Track 2 info:
  Preemphasis:   none detected

  Metadata:
    TRACKNUMBER: 2

  CD-TEXT:
    title:     Probe Track Two
    performer: Probe Artist Two

  Paranoia status counts:
    none
"""

NONE_LINE = (
    "CD-TEXT:        none reported by libcdio (absent, or unreadable by this driver)"
)


# --- The fixture's report, field for field -----------------------------------


def test_the_disc_and_both_tracks_are_read_from_an_info_report() -> None:
    cd_text = parse_cd_text(INFO_WITH_CD_TEXT)
    assert cd_text.state == CD_TEXT_PRESENT
    assert cd_text.language == "unknown language"
    assert cd_text.claimed_tracks_tagged == 2
    assert cd_text.disc == CdTextFields(
        title="Probe Disc Title",
        performer="Probe Disc Performer",
        message="Probe disc message",
        upc_ean="0123456789012",
        discid="PROBE-DISCID",
    )
    assert cd_text.track(1) == CdTextFields(
        title="Probe Track One",
        performer="Probe Artist One",
        songwriter="Probe Writer One",
        composer="Probe Composer One",
        arranger="Probe Arranger One",
    )
    assert cd_text.track(2) == CdTextFields(
        title="Probe Track Two", performer="Probe Artist Two"
    )
    assert cd_text.track(3).is_empty()


def test_the_info_parser_carries_cd_text_into_disc_info() -> None:
    """One reader for `-I`: `parse_cyanrip_info` hands the text to this module."""
    info = parse_cyanrip_info(INFO_WITH_CD_TEXT)
    assert info.num_tracks == 2
    assert info.cd_text.state == CD_TEXT_PRESENT
    assert info.cd_text.disc.title == "Probe Disc Title"
    assert info.cd_text.track(2).title == "Probe Track Two"


def test_a_rip_logs_track_opener_reads_the_same_block() -> None:
    """A rip's log opens a block with `Track 1 read …`, not `info:`."""
    log = INFO_WITH_CD_TEXT.replace(
        "Track 1 info:", "Track 1 read with no error reported."
    )
    assert parse_cd_text(log).track(1).title == "Probe Track One"


def test_the_keys_are_libcdios_ten_in_its_order() -> None:
    assert KEYS == (
        "title",
        "performer",
        "songwriter",
        "composer",
        "message",
        "arranger",
        "isrc",
        "upc_ean",
        "genre",
        "discid",
    )


# --- The other states ---------------------------------------------------------


def test_none_reported_is_none_and_keeps_nothing() -> None:
    assert parse_cd_text(f"Disc tracks:    2\n{NONE_LINE}\n") == CdText(
        state=CD_TEXT_NONE
    )


def test_no_header_is_not_present_even_with_track_blocks() -> None:
    """Track blocks without a `present` header are not trusted."""
    body = INFO_WITH_CD_TEXT.split("Encoder:", 1)[1]
    assert parse_cd_text(body) == CdText(state=CD_TEXT_NOT_PRESENT)


def test_an_unknown_header_shape_is_unrecognised_and_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        cd_text = parse_cd_text("CD-TEXT:        maybe (who knows)\n    title: X\n")
    assert cd_text == CdText(state=CD_TEXT_UNRECOGNISED)
    assert "in no shape this build knows" in caplog.text


def test_a_second_header_makes_the_text_not_determined(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An echoed value with a line break can forge a header: keep nothing."""
    forged = INFO_WITH_CD_TEXT.replace(
        "Encoder:",
        "CD-TEXT:        present (English, 1 disc field, 0 of 2 tracks tagged)\n"
        "    title:     Forged\nEncoder:",
    )
    with caplog.at_level(logging.WARNING):
        cd_text = parse_cd_text(forged)
    assert cd_text == CdText(state=CD_TEXT_UNRECOGNISED)
    assert "2 CD-TEXT: header lines" in caplog.text


def test_a_track_block_printed_twice_is_dropped(
    caplog: pytest.LogCaptureFixture,
) -> None:
    doubled = INFO_WITH_CD_TEXT.replace(
        "  Paranoia status counts:\n    none\nTrack 2",
        "  CD-TEXT:\n    title: Other\n\n  Paranoia status counts:\n    none\nTrack 2",
    )
    with caplog.at_level(logging.WARNING):
        cd_text = parse_cd_text(doubled)
    assert cd_text.track(1).is_empty()
    assert cd_text.track(2).title == "Probe Track Two"
    assert "track 1 printed its CD-TEXT block twice" in caplog.text


# --- Values that are not the disc's text --------------------------------------


@pytest.mark.parametrize(
    "value",
    ["Bell\x07Title", "Broken � byte", "x" * (MAX_VALUE_CHARS + 1)],
    ids=["control-character", "replacement-character", "over-long"],
)
def test_a_value_that_is_not_the_discs_text_is_not_kept(
    value: str, caplog: pytest.LogCaptureFixture
) -> None:
    report = INFO_WITH_CD_TEXT.replace("Probe Disc Title", value)
    with caplog.at_level(logging.WARNING):
        cd_text = parse_cd_text(report)
    assert cd_text.disc.title == ""
    assert cd_text.disc.performer == "Probe Disc Performer"
    assert "not kept" in caplog.text


def test_the_forks_escapes_are_kept_as_written() -> None:
    """cyanrip prints a control character as `<U+0007>`: printable, so kept."""
    report = INFO_WITH_CD_TEXT.replace("Probe Disc Title", "Bell<U+0007>Title")
    assert parse_cd_text(report).disc.title == "Bell<U+0007>Title"


def test_a_repeated_key_keeps_the_first(caplog: pytest.LogCaptureFixture) -> None:
    report = INFO_WITH_CD_TEXT.replace(
        "    performer: Probe Disc Performer\n",
        "    performer: Probe Disc Performer\n    performer: Second\n",
    )
    with caplog.at_level(logging.WARNING):
        assert parse_cd_text(report).disc.performer == "Probe Disc Performer"
    assert "printed performer twice" in caplog.text


def test_an_unknown_key_is_skipped() -> None:
    report = INFO_WITH_CD_TEXT.replace(
        "    discid:    PROBE-DISCID\n",
        "    discid:    PROBE-DISCID\n    size_info: 12\n",
    )
    cd_text = parse_cd_text(report)
    assert cd_text.disc.discid == "PROBE-DISCID"
    assert cd_text.state == CD_TEXT_PRESENT


def test_a_blank_line_ends_the_disc_block() -> None:
    report = INFO_WITH_CD_TEXT.replace(
        "    message:   Probe disc message\n",
        "\n    message:   Probe disc message\n",
    )
    cd_text = parse_cd_text(report)
    assert cd_text.disc.performer == "Probe Disc Performer"
    assert cd_text.disc.message == ""


def test_a_non_string_is_no_line_at_all() -> None:
    assert parse_cd_text(None) == CdText()
    assert parse_cd_text(b"CD-TEXT: present") == CdText()


# --- Never raises --------------------------------------------------------------

_LINES = st.sampled_from(
    [
        "CD-TEXT:        present (English, 2 disc fields, 1 of 3 tracks tagged)",
        NONE_LINE,
        "CD-TEXT:",
        "  CD-TEXT:",
        "Track 1 info:",
        "Track 99 read successfully!",
        "    title:     A",
        "    performer: B",
        "    nonsense:  C",
        "    title:",
        "",
    ]
)


@settings(max_examples=300, deadline=None)
@given(st.lists(st.one_of(_LINES, st.text(max_size=80)), max_size=40))
def test_parse_never_raises(lines: list[str]) -> None:
    cd_text = parse_cd_text("\n".join(lines))
    assert cd_text.state in {
        CD_TEXT_PRESENT,
        CD_TEXT_NONE,
        CD_TEXT_UNRECOGNISED,
        CD_TEXT_NOT_PRESENT,
    }
    if cd_text.state != CD_TEXT_PRESENT:
        assert cd_text.disc.is_empty() and cd_text.tracks == ()
