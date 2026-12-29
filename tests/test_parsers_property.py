"""Property-based tests for the six external-output parsers.

(Until 2026-07-31 the docstring said "the three" parsers, meaning the ones for
the previous backend's output. It was written when there were three and that
backend was in use; the imports below now cover six — `cd_info`, `cyanrip_info`,
`cyanrip_log`, `drive_list`, `eac_log` and `rip_log` — and cyanrip has been the
sole backend since KDD-18. **The import list is the roster**, the way it is in
`test_surface_consistency.py`: a parser absent from it is not fuzzed here.)

These complement the example-based `test_parsers_*` files. Example tests
prove the parsers handle the *known* shapes; these prove they uphold a
hard invariant across a huge space of *unknown* inputs:

    A parser must NEVER raise on arbitrary text — it degrades to empty /
    default values instead.

That invariant is exactly what a real-hardware regression needs: an external CLI's
output can drift between releases, and the GUI calls these parsers at startup
(drive list) and after a rip (log). A parser that throws on unexpected bytes is
what makes the whole window vanish — see the startup-resilience fix. Hypothesis
generates hundreds of adversarial inputs and shrinks any failure to a minimal
reproducer.

**What Hypothesis cannot reach, and where that lives instead.** Random text never
produces a 4301-digit run, so the CPython integer-conversion ceiling is invisible
to the fuzzer — every parser here passed while six of them raised on it. The
boundary is pinned explicitly: for `cyanrip_log` in
`test_an_absurdly_long_number_never_raises` below, and across every parser (plus a
structural sweep for new unguarded conversions) in
`tests/test_never_raises_contract.py`. A green run here is not the whole contract.

Hypothesis docs: https://hypothesis.readthedocs.io/
"""

from __future__ import annotations

import json
import re

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from platterpus.deps.ripper_manifest import parse_manifest
from platterpus.disc_mcn import LINE as DISC_MCN_LINE
from platterpus.disc_mcn import MCN_STATES, DiscMcn
from platterpus.disc_mcn import read_value as read_disc_mcn
from platterpus.kept_read import STATES as KEPT_READ_STATES
from platterpus.kept_read import instant_state
from platterpus.parsers.cd_info import DiscInfo, parse_cd_info
from platterpus.parsers.cyanrip_info import parse_cyanrip_info
from platterpus.parsers.cyanrip_log import (
    INTERRUPTED_BETWEEN_TRACKS,
    INTERRUPTED_MID_READ,
    INTERRUPTED_NOT_DETERMINED,
    InterruptionPoint,
    finished_track,
    interruption_point,
    looks_like_cyanrip_log,
    parse_cyanrip_log,
    secure_rerip_limit_agreement,
    secure_rerip_limit_kept_read,
    secure_rerip_limit_stop,
    secure_rerip_progress,
    secure_rerip_read_checksum,
    secure_rerip_verdict_converged,
    track_not_read_whole,
)
from platterpus.parsers.cyanrip_unclaimed import SAMPLE_HEAD, SAMPLE_TAIL
from platterpus.parsers.drive_list import DriveDescriptor, parse_drive_list
from platterpus.parsers.eac_log import (
    eac_log_producer,
    eac_log_producer_line,
    looks_like_eac_log,
    parse_eac_copy_crcs,
)
from platterpus.parsers.rip_log import RipLog, parse_rip_log
from platterpus.record_reads import STATES as RECORD_READS_STATES
from platterpus.record_reads import parse_distinct_reads
from platterpus.record_track_v11 import STATES as RECORD_V11_STATES
from platterpus.record_track_v11 import isrc_disc_read_meaning
from platterpus.record_track_v11 import parse_row as parse_record_v11_row
from platterpus.record_track_v17 import STATES as RECORD_V17_STATES
from platterpus.record_track_v17 import parse_row as parse_record_v17_row
from platterpus.reread_limit import STOPPED_BY as REREAD_STOPPED_BY
from platterpus.reread_limit import TIME_LIMIT_STATES as REREAD_TIME_LIMIT_STATES
from platterpus.reread_limit import request_words as reread_request_words
from platterpus.reread_limit import time_limit_state as reread_time_limit_state
from platterpus.session_gap import SESSION_GAP_NOT_DETERMINED, read_session_gap
from platterpus.verified_read_chase import securing_pass_read_checksums

# `deadline=None`: the parsers are fast, but CI runners are noisy and we
# don't want a timing blip to fail a correctness test.
_SETTINGS = settings(max_examples=300, deadline=None)


# --- A vocabulary of plausible-but-mangled parser-input lines -------------
#
# Pure st.text() is great for "never crash", but most random strings miss
# the parser's interesting branches. This strategy mixes real line shapes
# from the formats these parsers read (with random fills) and garbage, so the
# state machines actually get exercised on near-miss input — the "unexpected" tier of cases.

_FRAGMENTS = st.sampled_from(
    [
        "drive: /dev/sr0, vendor: ACME, model: X, release: 1.0",
        "drive: , vendor: , model: , release: ",  # empty-ish fields
        "       Configured read offset: 667",
        "       Configured read offset: not-a-number",  # bad int
        "       Can defeat audio cache: True",
        "       Can defeat audio cache: maybe",  # unrecognized bool
        "CDDB disc id: 940A6A0B",
        "MusicBrainz disc id wzr8h2ssXg4",
        "Disc duration: 01:02:08.026, 16 audio tracks",
        "Disc duration: ?, audio tracks",  # no number
        "Tracks:",
        # The `-Z` loop's lines and the line that ends a track's reads (TASKS R7).
        "Repeating ripping (0 out of 2 matches for current checksum C96464AB)",
        "Done; (2 out of 2 matches for current checksum E0036697)",
        "Done; (repeat limit of 5 reads reached; at most 1 read agreed)",
        "Track 5 read successfully!",
        "Track 99999999999999999999 read with errors.",
        # --- v0.5.12 EAC-layout fields. Without these the fuzzer cannot steer
        # into the new branches at all: st.text() will never emit "Start LSN:"
        # by chance, so the never-raises property was silently not covering them
        # (review finding, 2026-07-28). Each shape includes a hostile variant.
        "Album:          Every Breath You Take: The Classics",
        "Album:          ",  # padded, value-less — must not become " "
        "Album artist:   The Police",
        "C2 errors:      unsupported by drive",
        "C2 errors:      supported by drive",  # capability, NOT use
        "C2 errors:      supported by drive, not used",
        "C2 errors:      unknown (capabilities query failed)",
        # The fork's PROPOSED wordings (round 39 lap 3 S14; not built).
        "C2 errors:      not declared by drive (capabilities page, not measured)",
        "C2 errors:      declared supported by drive (capabilities page), not used",
        "C2 errors:      unknown (" + "(" * 300,  # unbalanced, over the bound
        "C2 errors:      ",
        "Paranoia level: max",
        "Paranoia level: none",
        "Paranoia level: wibble",  # unrecognised → must not become "Secure"
        "    Start LSN:   0 (with offset: 1)",
        "    End LSN:     14486 (with offset: 14488)",
        "    Start LSN:   99999999999999999999999999",  # huge but parseable
        "    End LSN:     " + "9" * 4400,  # over CPython's int() digit ceiling
        "    Start LSN:   500",
        "    End LSN:     4",  # end < start — inverted geometry
        "    Pregap LSN:  none",
        "    Pregap LSN:  150",
        "Gaps:",
        "    None signalled",
        "Overread mode:  fill with silence in lead-in/lead-out",
        "  1:",
        "    Peak level: 0.9",
        "    Peak level: not-a-float",  # bad float
        "    Extraction speed: 8.0 X",
        "    Extraction quality: 100.00 %",
        "    AccurateRip v1:",
        "      Confidence: 5",
        "      Confidence: lots",  # bad int
        "Log created by: whipper 0.10.0",  # the legacy log format's real header
        "SHA-256 hash: deadbeef",
        # cyanrip -I report shapes (exercise the cyanrip_info parser).
        "Disc tracks:    16",
        "Disc tracks:    many",  # bad int
        "DiscID:         xA2hjkk0Jl0gKKtIdYuTje4JTXY-",
        "CDDB ID:        c50a780f",
        "MusicBrainz URL:",
        "https://musicbrainz.org/cdtoc/attach?id=x",
        "(null)",  # printf'd NULL after the URL label
        # cyanrip log shapes (exercise the cyanrip_log parser).
        "Track 5 ripped and encoded successfully!",
        "Track 5 ripped and encoded with errors.",
        "  EAC CRC32:     A1B2C3D4 (after 2 rips)",
        "    Accurip v1:  12345678 (accurately ripped, confidence 3)",
        "    Accurip v1:  12345678 (confidence lots)",  # bad int
        "Offset:         +667 samples",
        "Tracks ripped accurately: 1/2",
        "Ripping errors: many",  # bad int
        # `.20`'s skip suffix (round 30 lap 9 S11), and near misses of it: a new
        # optional group is a new never-raises surface.
        "Ripping errors: 2589 (including 2586 paranoia skips)",
        "Ripping errors: 1 (including 1 paranoia skip)",
        "Ripping errors: 3 (including many paranoia skips)",  # bad int
        "Ripping errors: 3 (including " + "9" * 30 + " paranoia skips)",  # > uint64
        "Ripping errors: 3 (including",  # cut off mid-suffix
        # The round 41 lap 1 S16 wording, every part named (TASKS R174), and near
        # misses of it: the `parts` group is a new never-raises surface.
        "Ripping errors: 57 (28 frame reads failed, 28 paranoia skips, "
        "1 track not finished)",
        "Ripping errors: 9 (2 frame reads failed, 7 sectors with bad Q)",
        "Ripping errors: 3 (3 frame reads failed, and more)",
        "Ripping errors: 3 (" + "9" * 30 + " paranoia skips)",  # > uint64
        "Ripping errors: 3 (1 frame read failed,",  # cut off mid-list
        "Encoder errors: 1 track failed (3); 17 tracks encoded",
        # The album loudness/peak rows cyanrip OWNS (their P2, fork round 8+).
        # Both the well-formed shape and the ways a reworded or corrupted line
        # can arrive, because these are what the parser now PREFERS over
        # FFmpeg's disclaimed sub-header block — a new preferred source is a new
        # never-raises surface.
        "Album integrated loudness (R128): -7.4 LUFS",
        "Album loudness range (R128):      3.0 LU (-10.0 to -6.9 LUFS)",
        "Album sample peak level:          0.0 dBFS",
        "Album true peak level:            0.3 dBFS",
        "Album integrated loudness (R128): NaN LUFS",  # not a number
        "Album loudness range (R128):      -- LU",  # no digits at all
        "Album sample peak level:          1e400 dBFS",  # overflows float()
        "Album true peak level:",  # label with no value
        # The pre-log replay block and its contents (ignored, with reasons).
        "--- output before this log was opened ---",
        "Opening drive...",
        "Checking /dev/sr0 for cdrom...",
        "--- end of pre-log output ---",
        "Stopping, ripping incomplete!",
        # The fork's `+platterpus.23` (upstream rc3) lines, each with a near miss:
        # two disc lines and a data track's block, read at cyanrip@aa45b975 (see
        # `tests/test_cyanrip_rc3_readiness.py`). New branches, so new fuzz input.
        "AccurateRip ID: 00000672-0000130b-14000603",
        "AccurateRip ID: 00000672-0000130b",  # two words
        "AcoustID:       unsupported (built without libchromaprint)",
        "Track 1 is data, skipping:",
        "Track 1 ripped successfully!",
        "Track 1 ripped with errors.",
        "  CRC32:         1A2B3C4D",
        "  CRC32:         nothex!!",  # not 8 hex digits
        "  Sector EDC:    all 150 sectors match",
        "  Sector EDC:    1 of 150 sectors mismatched",
        "Sector EDC mismatch at LSN 10!",
        "Frame read failed at LSN " + "9" * 4400 + "!",  # over the digit ceiling
        # The fork's `.27` per-track read time below `Elapsed:` (round 36 lap 7
        # S5), with near misses.
        "    Kept read began:    2026-10-21T09:23:27Z",
        "    Kept read began:    2026-13-45T25:61:00Z",  # the shape, not a date
        "    Kept read began:    " + "9" * 4400,  # over the digit ceiling
        "    Kept read began:    yesterday",
        # The fork's PROPOSED `-Z` time limit (round 36 lap 10 S11), verbatim, with
        # near misses: three new branches, so new fuzz input.
        "Re-read limit:  600 s a track, checked between whole-track reads",
        "Re-read limit:  0 s a track, checked between whole-track reads",
        "Re-read limit:  " + "9" * 4400 + " s a track",  # over the digit ceiling
        "Re-read limit:  ten minutes",
        "Done; (time limit of 600 s reached after 4 reads; at most 2 reads agreed)",
        "Done; (time limit of 600 s reached after 4 reads; at most 2 reads agreed; "
        "kept 1FFC9968, read 2 times, which AccurateRip matches at confidence 200; "
        "last read 0A0B0C0D, not kept)",
        "Done; (time limit of " + "9" * 4400 + " s reached after 4 reads)",
        "Done; (time limit of 600 s reached; repeat limit of 5 reads reached)",
        "  Secure re-read:  did NOT converge after 4 reads (time limit of 600 s "
        "reached)",
        "  Secure re-read:  did NOT converge after "
        + "9" * 4400
        + " reads (time limit of 600 s reached)",
        # And the footer's files a failed encoder left (S6), which count only
        # below an `Encoder errors:` line that names a failed track.
        "Encoder errors: 2 tracks failed (2, 3); 1 track encoded",
        "    not written whole: o/2.flac",
        "    not written whole: " + "x" * 5000,  # past our path bound
        "    not written whole: \x00\x1b[31m",  # control characters
        "    not written whole:",  # no path at all
        # EAC log shapes (exercise the eac_log parser).
        "Exact Audio Copy V1.8 from 15. July 2024",
        # Our EAC-layout export's first line, new wording and the one 0.6.62 and
        # earlier wrote (exercise `eac_log_producer`'s own-banner branch).
        "Platterpus rip log in EAC's layout, not produced by Exact Audio Copy",
        "Exact Audio Copy-compatible log generated by Platterpus",
        "Track  1",
        "Track  not-a-number",  # bad track number
        "     Copy CRC B0D122E7",
        "     Copy CRC nothex!!",  # not 8 hex digits
        "     Test CRC B0D122E7",
        ":::::",  # degenerate colons
        "",  # blank line
        "\t\t\t",  # whitespace only
    ]
)

_noisy_text = st.lists(_FRAGMENTS, max_size=40).map("\n".join)

# The full input strategy: either fully-random text or noisy near-miss text.
_any_text = st.one_of(st.text(max_size=2000), _noisy_text)


# --- Invariant 1: never raises, always returns the right type -------------


@_SETTINGS
@given(
    st.one_of(
        _any_text,
        st.builds(
            "Track {} {}".format,
            st.text(max_size=8000),
            st.sampled_from(
                [
                    "read successfully!",
                    "read with errors.",
                    # The fork's proposed rename (round 36 lap 8 S26).
                    "read with no error reported.",
                    "is data:",
                    "ripped",
                    # `+platterpus.23`: a data track's outcome and its -X opener.
                    "ripped successfully!",
                    "ripped with errors.",
                    "is data, skipping:",
                ]
            ),
        ),
    )
)
def test_finished_track_never_raises(text: str) -> None:
    """The live track-done reader over any line, including a 5000-digit number."""
    result = finished_track(text)
    assert result is None or (
        isinstance(result[0], int) and isinstance(result[1], bool)
    )


_digits = st.text(alphabet="0123456789", max_size=12)


@_SETTINGS
@given(
    st.one_of(
        _any_text,
        st.builds(
            "{}Repeating ripping ({} out of {} matches{}".format,
            st.sampled_from(["", "  ", "\t"]),
            _digits,
            _digits,
            st.text(max_size=200),
        ),
    )
)
def test_secure_rerip_progress_never_raises(text: str) -> None:
    """A `Repeating ripping` line, parsed since 2026-10-05 for its match count."""
    result = secure_rerip_progress(text)
    assert result is None or (
        isinstance(result, tuple)
        and len(result) == 2
        and all(isinstance(n, int) and n >= 0 for n in result)
    )


@_SETTINGS
@given(
    st.one_of(
        _any_text,
        st.builds(
            "{}{} ({} out of {} matches for current checksum {}".format,
            st.sampled_from(["", "  ", "\t"]),
            st.sampled_from(["Repeating ripping", "Done;", "Done; (no matches"]),
            _digits,
            _digits,
            st.text(max_size=40),
        ),
    )
)
def test_secure_rerip_read_checksum_never_raises(text: str) -> None:
    """The checksum of one `-Z` read (TASKS R7): eight hex digits or None."""
    result = secure_rerip_read_checksum(text)
    assert result is None or (
        len(result) == 8 and result == result.upper() and int(result, 16) >= 0
    )


@_SETTINGS
@given(
    st.one_of(
        _any_text,
        st.builds(
            "Done; (repeat limit of 3 reads reached; kept {}, read {} time{}, which "
            "AccurateRip matches at confidence {}{}".format,
            st.text(alphabet="0123456789ABCDEFabcdefg", max_size=10),
            _digits,
            st.sampled_from(["", "s"]),
            _digits,
            st.text(max_size=60),
        ),
    )
)
def test_secure_rerip_limit_kept_read_never_raises(text: str) -> None:
    """The fork's proposed kept-read clause (round 36 lap 4 S11, TASKS R7)."""
    result = secure_rerip_limit_kept_read(text)
    assert result is None or (
        len(result.crc) == 8
        and result.reads >= 1
        and result.accuraterip_confidence >= 1
    )


@_SETTINGS
@given(
    st.one_of(
        _any_text,
        st.builds(
            "{}{}time limit of {} s reached after {} read{}{}".format,
            st.sampled_from(["", "  ", "\t"]),
            st.sampled_from(["Done; (", "  Secure re-read:  did NOT converge ("]),
            _digits,
            _digits,
            st.sampled_from(["", "s"]),
            st.text(max_size=60),
        ),
        st.builds(
            "{}{}repeat limit{}{}".format,
            st.sampled_from(["", "  "]),
            st.sampled_from(["Done; (", "Done; (no matches found, but hit "]),
            st.sampled_from(["", " of ", " hit"]),
            st.text(max_size=40),
        ),
        # `.39`'s stop on request, the `Done;` line and the block's row.
        st.builds(
            "{}{}stopped on request{}{} whole read{}{}".format,
            st.sampled_from(["", "  "]),
            st.sampled_from(["Done; (", "  Secure re-read:  did NOT converge ("]),
            st.sampled_from(
                ["", " between reads, after ", " during read 9999999999999, after "]
            ),
            _digits,
            st.sampled_from(["", "s"]),
            st.text(max_size=60),
        ),
    )
)
def test_secure_rerip_limit_stop_never_raises(text: str) -> None:
    """Which limit stopped a `-Z` re-read (the fork's round 36 lap 10 S11), or
    `.39`'s stop on request (round 46 lap 3 S5, S6), drawn below.

    A known kind or None, and a limit is only ever named on a line the verdict
    reader calls NOT converged: a stop beside a convergence would contradict it.
    """
    result = secure_rerip_limit_stop(text)
    assert result is None or (
        result.kind in REREAD_STOPPED_BY
        and secure_rerip_verdict_converged(text) is not True
        and (result.time_limit_seconds is None or result.time_limit_seconds >= 1)
    )
    # The person's stop in words never raises, and is said only for a request.
    words = reread_request_words(result)
    assert isinstance(words, str)
    assert (words != "") == (result is not None and result.kind == "request")


@_SETTINGS
@given(
    st.one_of(
        _any_text,
        st.builds(
            "Track {} not read whole: stopped on request before a whole read "
            "finished{}".format,
            st.text(alphabet="0123456789-x ", max_size=12),
            st.text(max_size=20),
        ),
    )
)
def test_track_not_read_whole_never_raises(text: str) -> None:
    """`.39`'s line for a track stopped before a whole read (round 46 lap 3 S7):
    a track number of at most four digits, or None."""
    result = track_not_read_whole(text)
    assert result is None or (isinstance(result, int) and 0 <= result <= 9999)


@_SETTINGS
@given(
    st.one_of(
        _any_text,
        st.builds("{} s a track{}".format, _digits, st.text(max_size=60)),
    )
)
def test_the_reread_time_limit_header_reader_never_raises(value: str) -> None:
    """The fork's proposed `Re-read limit:` value (round 36 lap 10 S11)."""
    state, seconds, _text = reread_time_limit_state(value)
    assert state in REREAD_TIME_LIMIT_STATES
    assert (seconds is not None and seconds >= 1) == (state == "read")


def _assert_disc_mcn_well_formed(mcn: DiscMcn) -> None:
    """What every `Disc MCN:` reading must hold, whatever it was given."""
    assert mcn.state in MCN_STATES
    if mcn.state in ("read", "all_zero"):
        assert re.fullmatch(r"[0-9]{13}", mcn.value, re.ASCII), mcn
        assert (mcn.value == "0" * 13) == (mcn.state == "all_zero")
    if mcn.state in ("none", "unknown"):
        assert mcn.reason and not mcn.value, mcn
    if mcn.state == "unrecognised":
        # Kept, never dropped: a non-empty value, bounded, with no raw control
        # character left in it (`inbound_text` escapes them).
        assert mcn.value and len(mcn.value) <= 200, mcn
        assert not re.search("[\x00-\x08\x0a-\x1f\x7f-\x9f]", mcn.value), mcn
    if mcn.state == "not_present":
        assert not mcn.value and not mcn.reason


@_SETTINGS
@given(
    st.one_of(
        _any_text,
        st.text(alphabet="0123456789", min_size=11, max_size=15),
        st.builds(
            "{} ({})".format,
            st.sampled_from(["none", "unknown", "0123456789012", ""]),
            st.text(max_size=200),
        ),
    )
)
def test_the_disc_mcn_reader_never_raises(value: str) -> None:
    """`Disc MCN:`'s value (TASKS R176; the fork's round 38 lap 3 S17), alone
    and as a line through both parsers, which must read it alike."""
    _assert_disc_mcn_well_formed(read_disc_mcn(value))
    line = f"Disc MCN:       {value}"
    from_info = parse_cyanrip_info(line).disc_mcn
    from_log = parse_cyanrip_log(line + "\n").disc_mcn  # a line is read once whole
    _assert_disc_mcn_well_formed(from_info)
    _assert_disc_mcn_well_formed(from_log)
    # One line, read alike by both, and never left `not_present` once the pattern
    # claims it (the floor: a reader that dropped every value would fail here).
    # A value carrying a line break makes other rows, which the two parsers
    # need not read alike, so the relation is asserted on single lines.
    if len(line.splitlines()) == 1 and "\n" not in line:
        assert from_info == from_log, value
        if DISC_MCN_LINE.match(line):
            assert from_log.state != "not_present", value


@_SETTINGS
@given(_any_text)
def test_securing_pass_read_checksums_never_raises(text: str) -> None:
    """The per-track `-Z` read values over any log text (TASKS R7)."""
    result = securing_pass_read_checksums(text)
    assert isinstance(result, dict)
    for number, values in result.items():
        assert isinstance(number, int)
        assert values and all(len(v) == 8 for v in values)


@_SETTINGS
@given(
    st.one_of(
        _any_text,
        st.builds("Done; (no matches found{}".format, st.text(max_size=200)),
        st.builds(
            "{}Done; (repeat limit of {} reads reached; at most {} read{} agreed{}".format,
            st.sampled_from(["", "  ", "\t"]),
            _digits,
            _digits,
            st.sampled_from(["", "s"]),
            st.text(max_size=200),
        ),
    ),
    st.lists(
        st.tuples(
            st.integers(min_value=0, max_value=10**6),
            st.integers(min_value=0, max_value=10**6),
        ),
        max_size=20,
    ),
)
def test_secure_rerip_limit_agreement_never_raises(
    line: str, progress: list[tuple[int, int]]
) -> None:
    """Never raises, and never claims fewer than one agreeing read: a read always
    agrees with itself, and an agreement of 0 would render as "did not agree"
    with nothing measured behind it."""
    result = secure_rerip_limit_agreement(line, progress)
    if result is not None:
        assert result.most_reads_agreed >= 1, (line, progress, result)
        # Only a limit-hit verdict carries a count at all.
        assert secure_rerip_verdict_converged(line) is False, line


@_SETTINGS
@given(
    st.one_of(
        _any_text,
        st.builds(
            "{}Done; ({} out of {} matches{}".format,
            st.sampled_from(["", "  ", "\t"]),
            st.text(alphabet="0123456789", max_size=12),
            st.text(alphabet="0123456789", max_size=12),
            st.text(max_size=200),
        ),
        st.builds("Done; (no matches found{}".format, st.text(max_size=200)),
        # The fork's proposed limit-hit wording (round 29 lap 1 S38), with absurd
        # counts and any tail.
        st.builds(
            "{}Done; (repeat limit of {} reads reached; at most {} reads agreed{}".format,
            st.sampled_from(["", "  ", "\t"]),
            st.text(alphabet="0123456789", max_size=12),
            st.text(alphabet="0123456789", max_size=12),
            st.text(max_size=200),
        ),
    )
)
def test_secure_rerip_verdict_converged_never_raises(text: str) -> None:
    """The worker grades a diagnostic by this answer, live, per ripper line — so it
    must answer tri-state for ANY line, including an absurd numerator."""
    result = secure_rerip_verdict_converged(text)
    assert result is None or isinstance(result, bool)
    # Stronger than "never raises" for the limit-hit shapes: whatever follows the
    # prefix, either wording is NEVER read as convergence. `True` here would be a
    # track that hit the repeat limit reported as verified.
    if re.match(r"\s*Done; \((?:no matches found|repeat limit)\b", text):
        assert result is False, text


@_SETTINGS
@given(
    n=st.text(alphabet="0123456789", min_size=1, max_size=30),
    m=st.text(alphabet="0123456789", max_size=30),
    noun=st.sampled_from(["skip", "skips", "skipz", ""]),
    tail=st.text(max_size=80),
)
def test_the_ripping_errors_skip_suffix_never_raises(
    n: str, m: str, noun: str, tail: str
) -> None:
    """`.20`'s `Ripping errors: N (including M paranoia skips)`, with any numbers.

    Added with the suffix's parse (round 30 lap 9 S11/S12). Stronger than "never
    raises": the drive's part is either not stated or a count between 0 and N,
    because the read-speed ladder steps the disc down on it.
    """
    line = f"Ripping errors: {n} (including {m} paranoia {noun}){tail}"
    parsed = parse_cyanrip_log(f"cyanrip 0.9.4\n{line}\n")
    skips = parsed.ripping_errors_paranoia_skips
    assert skips is None or (isinstance(skips, int) and skips >= 0)
    drive = parsed.drive_read_errors
    if drive is not None:
        assert isinstance(drive, int)
        assert 0 <= drive <= (parsed.ripping_errors or 0)


_PART_LABELS: list[str] = [
    "frame reads failed",
    "frame read failed",
    "sectors failing EDC",
    "sector failing EDC",
    "paranoia skips",
    "paranoia skip",
    "tracks not finished",
    "track not finished",
    "disc lookups failed",
    "disc lookup failed",
]


@_SETTINGS
@given(
    n=st.text(alphabet="0123456789", min_size=1, max_size=30),
    parts=st.lists(
        st.tuples(
            st.text(alphabet="0123456789", max_size=30),
            st.one_of(st.sampled_from(_PART_LABELS), st.text(max_size=40)),
        ),
        max_size=20,
    ),
    separator=st.sampled_from([", ", ",", " , ", "; "]),
    tail=st.text(max_size=80),
)
def test_the_ripping_errors_named_parts_never_raise(
    n: str, parts: list[tuple[str, str]], separator: str, tail: str
) -> None:
    """The round 41 lap 1 S16 wording, every part named, with any parts at all.

    Added with its parse (TASKS R174). Stronger than "never raises": every part
    is None or a count within the plausibility bound, every unknown part is
    counted whether kept or not, and the drive's part stays between 0 and N,
    because the read-speed ladder steps the disc down on it.
    """
    from platterpus.ripping_error_parts import (
        MAX_PLAUSIBLE_COUNT,
        MAX_UNKNOWN_KEPT,
        PART_FIELDS,
    )

    body = separator.join(f"{count} {label}" for count, label in parts)
    line = f"Ripping errors: {n} ({body}){tail}"
    parsed = parse_cyanrip_log(f"cyanrip 0.9.4\n{line}\n")
    named = parsed.ripping_error_parts
    if parsed.ripping_errors is not None:
        assert named is not None
    if named is not None:
        for name in PART_FIELDS:
            value = getattr(named, name)
            assert value is None or 0 <= value <= MAX_PLAUSIBLE_COUNT
        assert len(named.unknown) <= MAX_UNKNOWN_KEPT
        assert named.unknown_total == len(named.unknown) + named.unknown_elided
    drive = parsed.drive_read_errors
    if drive is not None:
        assert 0 <= drive <= (parsed.ripping_errors or 0)


@_SETTINGS
@given(
    st.one_of(
        _any_text,
        st.none(),
        st.integers(),
        st.builds("track {}, mid-read".format, st.text(max_size=60)),
        st.just("between tracks, no read in progress"),
    )
)
def test_interruption_point_never_raises(where: object) -> None:
    """The ``Interrupted at:`` classifier over anything, including a JSON value.

    Added 2026-09-28 with the classifier itself (the Full run's F5/F6). The audit
    hands it whatever a report's JSON holds, so a non-string is a real input, not a
    contrived one. The shape of the answer is asserted, not just its absence of an
    exception: a track number exists exactly when a read was in progress.
    """
    point = interruption_point(where)
    if point is None:
        return
    assert isinstance(point, InterruptionPoint)
    assert point.kind in {
        INTERRUPTED_MID_READ,
        INTERRUPTED_BETWEEN_TRACKS,
        INTERRUPTED_NOT_DETERMINED,
    }
    assert (point.track is not None) == (point.kind == INTERRUPTED_MID_READ)
    if point.track is not None:
        assert 1 <= point.track <= 99


@_SETTINGS
@given(st.text(max_size=400))
def test_a_tracks_to_rip_line_never_raises(value: str) -> None:
    """``Tracks to rip:`` with any value parses, and yields a real selection or none.

    The numbers are a CLAIM about which tracks the ripper was told to extract, and
    the EAC-compatible log counts against them, so the property asserted is the
    strong one: whatever the text, the answer is ``None`` or track numbers 1..99.
    """
    parsed = parse_cyanrip_log(f"cyanrip 0.9.3\nTracks to rip:  {value}\n")
    numbers = parsed.tracks_to_rip_numbers
    assert numbers is None or (
        numbers and all(isinstance(n, int) and 1 <= n <= 99 for n in numbers)
    )


@_SETTINGS
@given(_any_text)
def test_parse_drive_list_never_raises(text: str) -> None:
    result = parse_drive_list(text)
    assert isinstance(result, list)
    for drive in result:
        assert isinstance(drive, DriveDescriptor)
        # Declared optional-numeric fields hold their declared types.
        assert drive.read_offset is None or isinstance(drive.read_offset, int)
        assert drive.cache_defeat is None or isinstance(drive.cache_defeat, bool)
        assert isinstance(drive.device, str)


@_SETTINGS
@given(_any_text, st.sampled_from(["/dev/sr0", "/dev/cdrom", ""]))
def test_parse_fuser_pids_never_raises(text: str, device: str) -> None:
    """`fuser`'s output decides which processes the post-cancel rescue may signal
    (`drive_control.term_unsignalled_holders`), so what it returns is held too:
    positive PIDs, each once, and nothing the device's own name could supply."""
    from platterpus.drive_control import parse_fuser_pids

    pids = parse_fuser_pids(text, device)
    assert isinstance(pids, tuple)
    assert all(isinstance(p, int) and p > 0 for p in pids)
    assert len(pids) == len(set(pids))
    if device:
        assert parse_fuser_pids(f"{device}:\n", device) == ()


@_SETTINGS
@given(st.lists(_any_text, max_size=8), st.binary(max_size=200))
def test_the_rescues_record_reading_never_raises(
    argv: list[str], cmdline: bytes
) -> None:
    """Another process's command line decides whether the post-cancel rescue may
    signal it (TASKS R377, `cancel_rescue.cancelled_reader_only`), so reading it
    never raises, and a record name is a bare file name, never a path."""
    import tempfile
    from pathlib import Path

    from platterpus.cancel_rescue import argv_of, record_name_in

    name = record_name_in(argv)
    assert isinstance(name, str) and "/" not in name
    with tempfile.TemporaryDirectory() as root:
        (Path(root) / "7").mkdir()
        (Path(root) / "7" / "cmdline").write_bytes(cmdline)
        args = argv_of(7, Path(root))
        assert args is not None and all(isinstance(a, str) and a for a in args)
        assert isinstance(record_name_in(args), str)


@_SETTINGS
@given(_any_text)
def test_parse_cd_info_never_raises(text: str) -> None:
    result = parse_cd_info(text)
    assert isinstance(result, DiscInfo)
    assert isinstance(result.num_tracks, int)
    assert result.num_tracks >= 0


@_SETTINGS
@given(_any_text)
def test_parse_cyanrip_info_never_raises(text: str) -> None:
    result = parse_cyanrip_info(text)
    assert isinstance(result, DiscInfo)
    assert isinstance(result.num_tracks, int)
    assert result.num_tracks >= 0


@_SETTINGS
@given(_any_text)
def test_parse_cyanrip_log_never_raises(text: str) -> None:
    result = parse_cyanrip_log(text)
    assert isinstance(result, RipLog)
    # `album_loudness` is `dict[str, str]` all the way to the JSON report and to
    # `ui.rip_progress.loudness_summary_line`, which interpolates each value into
    # a label. A non-str (or a stray key) reaching either is a downstream defect
    # a "never raises" parser can still produce, so the shape is asserted here.
    assert isinstance(result.album_loudness, dict)
    for key, value in result.album_loudness.items():
        assert isinstance(key, str) and isinstance(value, str), (key, value)
        assert key in {
            "integrated_lufs",
            "lra_lu",
            "sample_peak_dbfs",
            "true_peak_dbfs",
        }, key
    for track in result.tracks:
        assert isinstance(track.number, int)
        for ar in (track.accuraterip_v1, track.accuraterip_v2):
            if ar is not None:
                assert ar.confidence is None or isinstance(ar.confidence, int)
    # The lines no rule read (TASKS R405): always counted by this parser, the
    # sample bounded (head and tail, each line cut) and never longer than the
    # count, so the report's elision mark can never claim a negative gap.
    total = result.unrecognised_lines_total
    assert isinstance(total, int) and total >= 0
    kept = result.unrecognised_lines
    assert len(kept) <= min(total, SAMPLE_HEAD + SAMPLE_TAIL), (total, kept)
    for line in kept:
        assert isinstance(line, str) and "\n" not in line and len(line) < 1000


#: A column-0 row no rule claims and no ignore lists: a label of our own coining.
_UNKNOWN_ROW = st.text(
    alphabet=st.characters(codec="utf-8", exclude_categories=("Cc", "Cs", "Zl", "Zp")),
    max_size=80,
).map(lambda value: f"Zq9 unknown row: {value}")


@_SETTINGS
@given(st.lists(_UNKNOWN_ROW, max_size=40), st.booleans())
def test_every_unclaimed_row_is_counted_and_the_addendum_never_is(
    rows: list[str], with_addendum: bool
) -> None:
    """The count is exact, the sample is its head and tail, and Platterpus's own
    addendum after cyanrip's lines adds nothing to it (TASKS R405)."""
    text = "cyanrip 0.9.4\n" + "".join(f"{row}\n" for row in rows)
    if with_addendum:
        text += "\n" + "=" * 72 + "\n[Platterpus auto-fix addendum]\n" + "=" * 72
        text += "\nOur prose at column 0.\n  Track 1 (01.flac): CRC 0A1B2C3D\n"
    result = parse_cyanrip_log(text)
    assert result.unrecognised_lines_total == len(rows)
    if len(rows) <= SAMPLE_HEAD + SAMPLE_TAIL:
        assert len(result.unrecognised_lines) == len(rows)
    else:
        assert len(result.unrecognised_lines) == SAMPLE_HEAD + SAMPLE_TAIL


@_SETTINGS
@given(_any_text)
def test_parse_rip_log_never_raises(text: str) -> None:
    result = parse_rip_log(text)
    assert isinstance(result, RipLog)
    assert isinstance(result.tracks, tuple)
    for track in result.tracks:
        assert isinstance(track.number, int)
        # Optional numerics keep their declared types or stay None.
        assert track.peak_level is None or isinstance(track.peak_level, float)
        assert track.extraction_speed is None or isinstance(
            track.extraction_speed, float
        )
        for ar in (track.accuraterip_v1, track.accuraterip_v2):
            if ar is not None:
                assert ar.confidence is None or isinstance(ar.confidence, int)


@_SETTINGS
@given(_any_text)
def test_parse_eac_copy_crcs_never_raises(text: str) -> None:
    result = parse_eac_copy_crcs(text)
    assert isinstance(result, dict)
    for number, crc in result.items():
        assert isinstance(number, int)
        # Only 8-hex-digit Copy CRCs are captured, always upper-cased.
        assert isinstance(crc, str) and len(crc) == 8
        assert crc == crc.upper()


@_SETTINGS
@given(_any_text)
def test_looks_like_log_sniffers_never_raise(text: str) -> None:
    """The format sniffers (used by the finish handler to pick a log parser)
    consume arbitrary text too, so they must classify, not crash."""
    assert isinstance(looks_like_cyanrip_log(text), bool)
    assert isinstance(looks_like_eac_log(text), bool)
    producer = eac_log_producer(text)
    assert producer in (None, "exact_audio_copy", "platterpus")
    # The two answers are one predicate, never two that can disagree.
    assert looks_like_eac_log(text) is (producer is not None)
    # And the line a caller quotes as the reason is the line that decided it:
    # classifying that line alone gives the same answer as the whole text.
    line = eac_log_producer_line(text)
    assert line is None or isinstance(line, str)
    assert eac_log_producer(line or "") == producer


# --- Invariant 2: a well-formed drive block round-trips -------------------
#
# If we synthesise a *valid* drive block, the parser must recover its
# fields exactly. This guards against over-eager "degrade to empty"
# behaviour swallowing good data.

_word = st.from_regex(r"[A-Za-z0-9 ]{1,12}", fullmatch=True)
_device = st.from_regex(r"/dev/sr[0-9]", fullmatch=True)
_release = st.from_regex(r"[0-9]{1,2}\.[0-9]{1,2}", fullmatch=True)


@_SETTINGS
@given(
    device=_device,
    vendor=_word,
    model=_word,
    release=_release,
    offset=st.integers(min_value=-2000, max_value=2000),
    cache=st.booleans(),
)
def test_drive_block_round_trips(
    device: str,
    vendor: str,
    model: str,
    release: str,
    offset: int,
    cache: bool,
) -> None:
    # vendor/model are .strip()'d by the parser; only compare meaningfully
    # when they survive stripping.
    block = (
        f"drive: {device}, vendor: {vendor}, model: {model}, release: {release}\n"
        f"       Configured read offset: {offset}\n"
        f"       Can defeat audio cache: {cache}\n"
    )
    drives = parse_drive_list(block)
    assert len(drives) == 1
    d = drives[0]
    assert d.device == device
    assert d.vendor == vendor.strip()
    assert d.model == model.strip()
    assert d.release == release
    assert d.read_offset == offset
    assert d.cache_defeat is cache


# --- Invariant 3: a metamorphic property ----------------------------------
#
# Concatenating N independent single-drive blocks yields exactly N drives.
# (The legacy drive-list output carried one block per call, but multi-drive
# output is on the roadmap; this pins the accumulator's flush logic.)


@_SETTINGS
@given(n=st.integers(min_value=0, max_value=8))
def test_concatenated_drive_blocks_count(n: int) -> None:
    block = "drive: /dev/sr0, vendor: ACME, model: X, release: 1.0\n"
    drives = parse_drive_list(block * n)
    assert len(drives) == n


# --- CPython's int() digit ceiling: a boundary, so tested as one -------------
#
# `int(str)` refuses more than 4300 digits (CPython >= 3.11), which made every
# unguarded numeric field in the cyanrip parser a never-raises hole — seven of
# them, all demonstrated raising (review finding, 2026-07-28). Hypothesis cannot
# find this unaided: a 4301-digit run never appears by chance in `st.text()`.
# Steering the fuzzer at it DID work, but cost 2m14s per run to rediscover one
# deterministic boundary — so it is pinned explicitly instead: cheaper, and it
# names the exact field that regressed when it fails.
_OVER_THE_DIGIT_LIMIT = "9" * 4301


@pytest.mark.parametrize(
    "line",
    [
        f"Offset:         +{_OVER_THE_DIGIT_LIMIT} samples",
        f"Track {_OVER_THE_DIGIT_LIMIT} ripped and encoded successfully!",
        f"Ripping errors: {_OVER_THE_DIGIT_LIMIT}",
        f"Ripping errors: 1 (including {_OVER_THE_DIGIT_LIMIT} paranoia skips)",
        f"    READ:          {_OVER_THE_DIGIT_LIMIT}",
        f"    Start LSN:   {_OVER_THE_DIGIT_LIMIT}",
        f"    End LSN:     {_OVER_THE_DIGIT_LIMIT}",
        f"    Pregap LSN:  {_OVER_THE_DIGIT_LIMIT}",
        f"  EAC CRC32:     A1B2C3D4 (after {_OVER_THE_DIGIT_LIMIT} rips)",
        f"  Accurip v1:  1234 (accurately ripped, confidence {_OVER_THE_DIGIT_LIMIT})",
        f"  Accurip 450: BF62 (matches Accurip DB, confidence {_OVER_THE_DIGIT_LIMIT})",
        # Parsed since 2026-09-28. The two-digit cap refuses it before any int().
        f"Tracks to rip:  1, {_OVER_THE_DIGIT_LIMIT}",
    ],
)
def test_an_absurdly_long_number_never_raises(line: str) -> None:
    """Every numeric field degrades to unknown instead of raising."""
    text = "\n".join(
        [
            "cyanrip 0.9.3",
            "Paranoia status counts:",
            "Track 1 ripped and encoded successfully!",
            line,
        ]
    )
    parse_cyanrip_log(text)  # must not raise


# --- The cyanrip fork's release manifest -------------------------------------
#
# Same contract as every other parser of external output: a best-effort answer or
# None, never an exception. This one is worth the property test twice over, because
# its `commit` field becomes an argument to `git checkout` inside the container — so
# "it did not raise" is the weaker half of what is being asserted here, and "it never
# emitted a commit we would not hand to a shell" is the stronger half.


@given(st.text(max_size=4000))
@settings(max_examples=300, suppress_health_check=[HealthCheck.too_slow])
def test_manifest_parse_never_raises_on_arbitrary_text(text: str) -> None:
    parse_manifest(text)  # must not raise


@given(
    st.recursive(
        st.none()
        | st.booleans()
        | st.integers()
        | st.floats(allow_nan=False, allow_infinity=False)
        | st.text(max_size=80),
        lambda children: (
            st.lists(children, max_size=6)
            | st.dictionaries(st.text(max_size=24), children, max_size=6)
        ),
        max_leaves=25,
    )
)
@settings(max_examples=300, suppress_health_check=[HealthCheck.too_slow])
def test_manifest_parse_never_raises_on_arbitrary_json(document: object) -> None:
    """Well-formed JSON of an arbitrary *shape* — the case plain text never reaches.

    Random text is almost never valid JSON, so it exercises the `json.loads` guard
    and little else. Generating structures instead is what actually reaches the
    field-by-field validation, which is where a wrong `isinstance` would live.
    """
    parse_manifest(json.dumps(document))


@given(st.text(max_size=200))
@settings(max_examples=300, suppress_health_check=[HealthCheck.too_slow])
def test_a_parsed_commit_is_always_shell_safe(commit: str) -> None:
    """**The property that matters, stated over all inputs rather than a fixture list.**

    Whatever the manifest says, anything that survives into a `RipperRelease` must be
    a bare lowercase hex sha of 7–40 characters. A table of hand-picked nasty strings
    proves the ones someone thought of; this proves the shape.
    """
    document = {
        "schema": 1,
        "project": "cyanrip-fork",
        "default_channel": "stable",
        "channels": {
            "stable": {
                "version": "0.9.4-rc1+platterpus.5",
                "commit": commit,
                "release_seq": 11,
                "handshake_round": 7,
                "round_closed": True,
                "install": "https://github.com/rmccann-hub/cyanrip/archive/x.tar.gz",
            }
        },
    }
    parsed = parse_manifest(json.dumps(document))
    if parsed is None:
        return
    row = parsed.channel("stable")
    if row is None:
        return
    assert re.fullmatch(r"[0-9a-f]{7,40}", row.commit), (
        f"a commit that reaches the build step must be a bare hex sha, got {row.commit!r}"
    )


# --- The fork's `.27` instant (`Kept read began:`, and `/11`'s `kept_read_began`) --
#
# One reader for both, so one property covers both callers: whatever the value,
# the answer is a known state, and a time is only ever handed back in the one
# form the log prints.


@given(
    st.one_of(
        st.text(max_size=80),
        st.from_regex(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(Z|[+-]\d{2}:\d{2})"),
        st.integers(),
        st.none(),
    ),
    st.booleans(),
)
@_SETTINGS
def test_the_kept_read_instant_reader_never_raises(
    value: object, offset_allowed: bool
) -> None:
    state, instant = instant_state(value, offset_allowed=offset_allowed)
    assert state in KEPT_READ_STATES
    assert instant == "" or re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", instant
    ), instant


# --- The `-j` record's `/11` keys (`record_track_v11`) -------------------------------


@given(
    st.dictionaries(
        st.sampled_from(["kept_read_began", "isrc_disc_read", "number"]),
        st.one_of(
            st.none(),
            st.booleans(),
            st.integers(),
            st.floats(),
            st.text(max_size=200),
            st.sampled_from(
                [
                    "read sub-channel",
                    "q frames",
                    "read sub-channel, again",
                    "disc image",  # the fork's round 36 lap 10 S12
                ]
            ),
        ),
    )
)
@_SETTINGS
def test_the_record_v11_row_reader_never_raises(row: dict[str, object]) -> None:
    record = parse_record_v11_row(row)
    assert record.kept_read_began_state in RECORD_V11_STATES
    assert record.isrc_disc_read_state in RECORD_V11_STATES
    # A meaning only for a word we read, never for one we could not.
    meaning = isrc_disc_read_meaning(record)
    assert (meaning is not None) == (record.isrc_disc_read_state == "read")


# --- The `-j` record's `/17` keys (`record_track_v17`, `record_reads`' `times`) -----

_record_scalar = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(),
    st.floats(),
    st.text(max_size=80),
)
_record_value = st.recursive(
    _record_scalar,
    lambda inner: st.one_of(
        st.lists(inner, max_size=6),
        st.dictionaries(
            st.sampled_from(["read", "began", "us", "x"]), inner, max_size=4
        ),
    ),
    max_leaves=20,
)


@given(
    st.dictionaries(
        st.sampled_from(["stopped_on_request", "stopped_read", "number"]),
        st.one_of(
            _record_value,
            st.sampled_from(["between_reads", "during_read", "before_a_whole_read"]),
            st.fixed_dictionaries(
                {
                    "read": st.integers(),
                    "began": st.sampled_from(["2027-01-15T08:01:00Z", "", "x"]),
                    "us": st.integers(),
                }
            ),
        ),
    )
)
@_SETTINGS
def test_the_record_v17_row_reader_never_raises(row: dict[str, object]) -> None:
    """`.39` rebuilt's per-track stop keys (the fork's round 46 lap 3 S8)."""
    record = parse_record_v17_row(row)
    assert record.stopped_on_request_state in RECORD_V17_STATES
    assert record.stopped_read_state in RECORD_V17_STATES
    # A read word only from the three; a stopped read only when one was stated.
    if record.stopped_on_request_state == "read":
        assert record.stopped_on_request in {
            "between_reads",
            "during_read",
            "before_a_whole_read",
        }
    if record.stopped_read_state in ("not_present", "not_stated"):
        assert record.stopped_read is None


@given(
    st.lists(
        st.dictionaries(
            st.sampled_from(["eac_crc", "count", "kept", "times"]), _record_value
        ),
        max_size=4,
    )
)
@_SETTINGS
def test_each_reads_times_never_raise(entries: list[dict[str, object]]) -> None:
    """`/17`'s `times` on each distinct read: any shape is read or refused, never
    raised, and a time is kept only as a whole number of microseconds."""
    reads = parse_distinct_reads({"reads": entries})
    assert reads.state in RECORD_READS_STATES
    for read in reads.reads:
        assert read.times_state in RECORD_READS_STATES
        for time in read.times:
            assert time.us is None or (isinstance(time.us, int) and time.us >= 0)
            assert time.read is None or time.read >= 1


@_SETTINGS
@given(
    st.one_of(
        _any_text,
        st.builds("not determined ({})".format, st.text(max_size=320)),
        st.builds(
            "not determined (the last-session query failed; {} frames cut by "
            "assumption)".format,
            st.integers(min_value=-5, max_value=10**12),
        ),
    )
)
def test_the_session_gap_reader_never_raises(value: str) -> None:
    """`.35`'s `Session gap:` value (the fork's round 42 lap 1 S7), alone and as
    a line inside a track block: a state from the two, the value always kept, a
    count only with the determined shape, and nothing raised."""
    gap = read_session_gap(value)
    assert gap.state in (SESSION_GAP_NOT_DETERMINED, "unrecognised")
    assert gap.text
    assert gap.frames_cut is None or (
        gap.state == SESSION_GAP_NOT_DETERMINED and gap.frames_cut >= 0
    )
    log = (
        "cyanrip 0.9.4-rc3+platterpus.35 (platterpus-fork-g1280aa4)\n"
        "Track 1 ripped and encoded successfully!\n"
        f"    End LSN:     599\n    Session gap: {value}\n"
    )
    parse_cyanrip_log(log)


# --- metaflac's tag export (TASKS R351) ---------------------------------------


@given(_any_text)
def test_the_metaflac_tag_export_parser_never_raises(text: str) -> None:
    """The tag view's reading of `metaflac --export-tags-to=-` is external output;
    whatever comes back, it is pairs of strings, never an exception."""
    from platterpus.parsers.metaflac_tags import MAX_TAGS, parse_exported_tags

    tags = parse_exported_tags(text)
    assert isinstance(tags, tuple) and len(tags) <= MAX_TAGS
    assert all(isinstance(n, str) and isinstance(v, str) for n, v in tags)
    assert all(n and n == n.strip() for n, _ in tags)


@given(_any_text)
def test_the_metaflac_stream_length_parser_never_raises(text: str) -> None:
    """The lyrics lookup's reading of `metaflac --show-sample-rate
    --show-total-samples` (TASKS R352): a positive length or None, never raised."""
    from platterpus.parsers.metaflac_tags import parse_stream_seconds

    seconds = parse_stream_seconds(text)
    assert seconds is None or (isinstance(seconds, float) and seconds > 0)


# --- LRCLIB's answer (TASKS R352) ---------------------------------------------

#: A record of an arbitrary shape, keyed by the fields the parser reads as well
#: as by random keys, so the field-by-field `isinstance` checks are reached.
_LRCLIB_FIELDS = st.sampled_from(
    [
        "id",
        "trackName",
        "artistName",
        "albumName",
        "duration",
        "instrumental",
        "plainLyrics",
        "syncedLyrics",
        "name",
        "message",
    ]
)
_JSON_VALUE = st.recursive(
    st.none()
    | st.booleans()
    | st.integers()
    | st.floats(allow_nan=False, allow_infinity=False)
    | st.text(max_size=200),
    lambda children: (
        st.lists(children, max_size=4)
        | st.dictionaries(st.text(max_size=16), children, max_size=4)
    ),
    max_leaves=20,
)


def _check_lrclib_record(raw: bytes | str) -> None:
    from platterpus.parsers.lrclib_reply import (
        MAX_LYRICS_BYTES,
        MAX_NAME_CHARS,
        parse_error,
        parse_record,
    )

    record = parse_record(raw)
    assert record.readable or record.problem
    for name in (record.track_name, record.artist_name, record.album_name):
        assert isinstance(name, str) and len(name) <= MAX_NAME_CHARS
        assert "\x00" not in name and "\n" not in name
    for text in (record.plain_lyrics, record.synced_lyrics):
        assert isinstance(text, str) and "\x00" not in text and "\r" not in text
        assert len(text.encode("utf-8")) <= MAX_LYRICS_BYTES
    assert record.duration_s is None or record.duration_s >= 0
    assert record.record_id is None or type(record.record_id) is int
    words = parse_error(raw)
    assert len(words.name) <= MAX_NAME_CHARS and len(words.message) <= MAX_NAME_CHARS


@given(st.one_of(_any_text, st.binary(max_size=2000)))
@settings(max_examples=300, suppress_health_check=[HealthCheck.too_slow])
def test_the_lrclib_reply_parser_never_raises_on_arbitrary_bytes(
    raw: bytes | str,
) -> None:
    """LRCLIB's answer is a server's bytes: whatever comes back, a screened record
    (or a reason it could not be read), and LRCLIB's own words for an error."""
    _check_lrclib_record(raw)


@given(st.dictionaries(st.one_of(_LRCLIB_FIELDS, st.text(max_size=8)), _JSON_VALUE))
@settings(max_examples=300, suppress_health_check=[HealthCheck.too_slow])
def test_the_lrclib_reply_parser_never_raises_on_arbitrary_json(
    document: dict[str, object],
) -> None:
    """Well-formed JSON of any shape, keyed by the fields the parser reads: what
    plain text never reaches is the field-by-field validation."""
    _check_lrclib_record(json.dumps(document))


# --- an MP3's ID3 tag, for its lyrics frame (TASKS R352) -----------------------


@given(st.binary(max_size=10), st.binary(max_size=3000))
@settings(max_examples=300, suppress_health_check=[HealthCheck.too_slow])
def test_the_id3_lyrics_frame_reader_never_raises(header: bytes, body: bytes) -> None:
    """ffmpeg wrote the tag, but it is a file's bytes: whatever they are, a new
    tag, nothing to do, or a reason, never an exception."""
    from platterpus.adapters.id3_lyrics import converted_tag, tag_size

    size, problem = tag_size(header)
    assert size is None or size >= 0
    assert isinstance(problem, str)
    new, why = converted_tag(b"ID3\x03\x00\x00" + header[6:10], body)
    assert new is None or (new[:3] == b"ID3" and not why)


@given(
    st.lists(
        st.tuples(
            st.sampled_from(["USLT", "uslt", "SYNCEDLYRICS", "X"]), st.text(max_size=60)
        ),
        max_size=5,
    )
)
@settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
def test_every_txxx_lyrics_frame_becomes_one_uslt(
    frames: list[tuple[str, str]],
) -> None:
    """Well-formed tags of TXXX frames in either encoding: the result is a tag
    that reads back, with one USLT frame exactly when a lyrics frame was there."""
    from platterpus.adapters.id3_lyrics import converted_tag, tag_size

    body = b""
    for description, value in frames:
        payload = (
            b"\x01"
            + description.encode("utf-16")
            + b"\x00\x00"
            + value.encode("utf-16")
        )
        body += b"TXXX" + len(payload).to_bytes(4, "big") + b"\x00\x00" + payload
    size = len(body)
    header = b"ID3\x03\x00\x00" + bytes(
        ((size >> 21) & 0x7F, (size >> 14) & 0x7F, (size >> 7) & 0x7F, size & 0x7F)
    )
    new, problem = converted_tag(header, body)
    wanted = any(d.casefold() == "uslt" for d, _ in frames)
    assert (new is not None) is wanted and problem == ""
    if new is not None:
        new_size, _ = tag_size(new[:10])
        assert new_size == len(new) - 10
        assert new.count(b"USLT\x00") >= 1
