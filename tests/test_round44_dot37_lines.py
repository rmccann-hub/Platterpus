"""What `.37` rewords and adds, read in BOTH forms (our round 44 lap 4 S9).

The fork's `.37` (`cyanrip@a815ed3`) rewords the lines its round 44 lap 3 gives in
S20 to S35, with the forms its lap 5 gives in S5 to S9. Our pinned ripper stays at
`.35` until round 44 closes, so each line is read here in its `.37` form AND its
`.35`/`.36` form, on the fork's exact text: their golden reference for `.37`
(`tests/fixtures/cyanrip_fork_golden_reference_r44_dot37.log` and
`cyanrip_fork_diagnostics15_golden_dot37.json`, byte for byte from
`cyanrip@a815ed3:docs/golden-reference.log` and `.diagnostics.json`) beside
`.35`'s (`cyanrip_fork_golden_reference_r42.log`), and otherwise the line their
source prints, filled in, cited where each test builds it.

Text only; no audio (Critical rule 8).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Final

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PySide6.QtWidgets import QApplication
from test_rip_worker import _FakeBackend, _FakeHandle, _params

from platterpus import c2_declaration, diagnostics, ripper_line_wordings
from platterpus.error_positions import report_block
from platterpus.failed_reads_report import ISSUE_FAILED_READS, findings
from platterpus.isrc_provenance import parse_isrcs
from platterpus.parsers import cyanrip_run_notes as notes
from platterpus.parsers.cyanrip_log import is_ripper_error_line, parse_cyanrip_log
from platterpus.parsers.cyanrip_offset_search import accept, parse_found_offset
from platterpus.record_failed_reads import (
    parse_c2_reads,
    parse_failed_reads,
    parse_track_drive_reads,
)
from platterpus.ripper_ending import RECORD_SCHEMA_PREFIX, STATE_READ, parse_ending
from platterpus.ripper_exit import describe_unrequested_exit
from platterpus.ripper_exit_class import OVERWRITE_REFUSED_SENTENCE, explain_failed_exit
from platterpus.verdict import accuraterip_db_max_confidence, track_accuraterip_partial
from platterpus.workers.rip_worker import RipWorker

_FIXTURES: Final[Path] = Path(__file__).parent / "fixtures"
_DOT37_LOG: Final[Path] = _FIXTURES / "cyanrip_fork_golden_reference_r44_dot37.log"
_DOT37_RECORD: Final[Path] = _FIXTURES / "cyanrip_fork_diagnostics15_golden_dot37.json"
_DOT35_LOG: Final[Path] = _FIXTURES / "cyanrip_fork_golden_reference_r42.log"
_DOT35_RECORD: Final[Path] = _FIXTURES / "cyanrip_fork_diagnostics14_golden_dot35.json"
#: A fork release that speaks the exit classes (`.25` on), as `test_rip_worker`.
_WITH_CLASSES_TAG: Final[str] = "platterpus-fork-g5f1d036"


def _dot37() -> str:
    return _DOT37_LOG.read_text(encoding="utf-8")


def _dot35() -> str:
    return _DOT35_LOG.read_text(encoding="utf-8")


def _unrecognised(text: str, caplog: pytest.LogCaptureFixture) -> list[str]:
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger="platterpus.parsers.cyanrip_log"):
        parse_cyanrip_log(text)
    return [
        str(r.args) for r in caplog.records if "unrecognised top-level" in r.message
    ]


# --- the golden reference, as published ---------------------------------------------


def test_the_fixture_is_the_whole_dot37_log() -> None:
    text = _dot37()
    assert text.startswith("cyanrip 0.9.4-rc3+platterpus.37 (platterpus-fork-g9c5590a)")
    assert "Log FUN512:" in text
    assert len(text.splitlines()) >= 250


def test_no_top_level_line_of_the_dot37_log_goes_unrecognised(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """`Cover art not looked up:` (S24) and `Output folder:` (S23) are claimed."""
    assert "Cover art not looked up: no MusicBrainz release ID.\n" in _dot37()
    assert not _unrecognised(_dot37(), caplog)
    assert len(parse_cyanrip_log(_dot37()).tracks) == 3


def test_the_dot37_record_reads_through_our_record_readers() -> None:
    """`/15` is recognised by its prefix, as every record since `/10`."""
    text = _DOT37_RECORD.read_text(encoding="utf-8")
    data = json.loads(text)
    assert data["schema"] == "cyanrip-diagnostics/15"
    assert data["schema"].startswith(RECORD_SCHEMA_PREFIX)
    assert data["cyanrip"]["version"] == "0.9.4-rc3+platterpus.37"
    ending = parse_ending(text)
    assert ending.state == STATE_READ and ending.exit_code == 0
    reading = parse_isrcs(text)
    assert reading.state == STATE_READ
    assert [t.number for t in reading.tracks] == [1, 2, 3]


# --- S25: the per-track AccurateRip rows, `Accurip` and `AccurateRip` -----------------


def test_both_spellings_of_the_track_rows_read_the_same_facts() -> None:
    """`.35` prints `  Accurip:       disabled` / `    Accurip v1:  BAE96A9D`;
    `.37` prints `  AccurateRip:   disabled` / `    AccurateRip v1:  BAE96A9D`,
    the same image, so every value must come out equal."""
    assert "    AccurateRip v1:  BAE96A9D\n" in _dot37()
    assert "    Accurip v1:  BAE96A9D\n" in _dot35()
    new, old = parse_cyanrip_log(_dot37()), parse_cyanrip_log(_dot35())
    for a, b in zip(new.tracks, old.tracks, strict=True):
        for field in ("accuraterip_v1", "accuraterip_v2", "accuraterip_offset"):
            got, want = getattr(a, field), getattr(b, field)
            assert got is not None and want is not None, field
            assert got.local_crc == want.local_crc
        assert a.accuraterip_lookup == b.accuraterip_lookup == "disabled"
    assert [t.accuraterip_v1.local_crc for t in new.tracks if t.accuraterip_v1] == [
        "BAE96A9D",
        "7A5C1F5E",
        "CEDEB120",
    ]


def _found_block(new: bool, tail450: str) -> tuple[str, str]:
    """Track 1's AccurateRip rows in a found disc, in each spelling: the golden
    block and its replacement (`cyanrip@a815ed3:src/cyanrip_log.c:1107-1184`)."""
    if new:
        before = (
            "  AccurateRip:   disabled\n"
            "    AccurateRip v1:  BAE96A9D\n"
            "    AccurateRip v2:  C0772401\n"
            "    AccurateRip 450: 00000000\n"
        )
        after = (
            "  AccurateRip:   disc found in database (max confidence: 200)\n"
            "    AccurateRip v1:  BAE96A9D (not found, either a new pressing, or bad rip)\n"
            "    AccurateRip v2:  C0772401 (not found, either a new pressing, or bad rip)\n"
            f"    AccurateRip 450: 57722DDE ({tail450})\n"
        )
    else:
        before = (
            "  Accurip:       disabled\n"
            "    Accurip v1:  BAE96A9D\n"
            "    Accurip v2:  C0772401\n"
            "    Accurip 450: 00000000\n"
        )
        after = (
            "  Accurip:       disc found in database (max confidence: 200)\n"
            "    Accurip v1:  BAE96A9D (not found, either a new pressing, or bad rip)\n"
            "    Accurip v2:  C0772401 (not found, either a new pressing, or bad rip)\n"
            f"    Accurip 450: 57722DDE ({tail450})\n"
        )
    return before, after


@pytest.mark.parametrize(
    ("new", "tail"),
    [
        (True, "matches AccurateRip, confidence 200, one frame only; whole-track "
               "checksums not found"),
        (False, "matches Accurip DB, confidence 200, one frame only; whole-track "
                "checksums not found"),
    ],
)  # fmt: skip
def test_a_one_frame_match_reads_alike_in_both_wordings(new: bool, tail: str) -> None:
    text = _dot37() if new else _dot35()
    before, after = _found_block(new, tail)
    assert text.count(before) == 1, "the fixture changed under this test"
    track = parse_cyanrip_log(text.replace(before, after)).tracks[0]
    assert track.accuraterip_offset is not None
    assert track.accuraterip_offset.confidence == 200
    assert track_accuraterip_partial(track) is True
    assert accuraterip_db_max_confidence(track.accuraterip_lookup) == 200


@pytest.mark.parametrize(
    ("new", "tail"),
    [
        (True, "found in AccurateRip with a confidence of 12, not above 150, the "
               "threshold for a one-frame match; whole-track checksums not found"),
        (False, "found in Accurip DB with a confidence of 12, not above 150, the "
                "threshold for a one-frame match; whole-track checksums not found"),
    ],
)  # fmt: skip
def test_a_found_but_uncounted_frame_is_no_match_in_either_wording(
    new: bool, tail: str
) -> None:
    """`a confidence of N` is never `confidence N` (the fork's round 30 note)."""
    text = _dot37() if new else _dot35()
    before, after = _found_block(new, tail)
    track = parse_cyanrip_log(text.replace(before, after)).tracks[0]
    assert track.accuraterip_offset is not None
    assert track.accuraterip_offset.local_crc == "57722DDE"
    assert track.accuraterip_offset.confidence is None
    assert track_accuraterip_partial(track) is False


# --- S24, S25: the lookup's own lines ------------------------------------------------

#: Each line's two forms, with whether it is a failure: `.35`'s at
#: `cyanrip@52bde2d:src/accurip.c:299-424` and `src/coverart.c:484`, `.37`'s at
#: `cyanrip@a815ed3:src/accurip.c:303-449` and `src/coverart.c:540`.
_LOOKUP_LINES: Final[list[tuple[str, str, bool]]] = [
    ("Unable to get AccuRIP DB data: missing entry!",
     "AccurateRip has no entry for this disc.", False),
    ("No MusicBrainz release ID at cover art lookup, cannot search Cover Art DB!",
     "Cover art not looked up: no MusicBrainz release ID.", False),
    ("Disc has no audio tracks, skipping AccuRIP DB!",
     "AccurateRip not looked up: the disc has no audio tracks.", False),
    ("Unable to get AccuRIP DB data: Couldn't resolve host name",
     "AccurateRip lookup failed: Couldn't resolve host name", True),
    ("Unable to get AccuRIP DB data: the response is larger than 4 MiB!",
     "AccurateRip lookup failed: the response is larger than 4 MiB", True),
    ("AccuRIP DB data error, got unexpected number of bytes!",
     "AccurateRip lookup failed: the response has an unexpected number of bytes",
     True),
    ("Unable to read AccuRIP DB data: Invalid data found when processing input!",
     "AccurateRip lookup failed: Invalid data found when processing input", True),
]  # fmt: skip


@pytest.mark.parametrize(("old", "new", "failure"), _LOOKUP_LINES)
def test_each_lookup_line_means_the_same_in_both_forms(
    old: str, new: str, failure: bool
) -> None:
    """A disc AccurateRip does not hold is an expected condition in BOTH forms: the
    old `Unable to ...` no longer counts as a ripper error line (rip_health)."""
    assert is_ripper_error_line(old) is failure
    assert is_ripper_error_line(new) is failure
    first, second = (
        ripper_line_wordings.classify(old),
        ripper_line_wordings.classify(new),
    )
    assert first is not None and second is not None
    assert first.form == "old" and second.form == "new"
    assert second.name == first.name


@pytest.mark.parametrize(("old", "new", "failure"), _LOOKUP_LINES)
def test_each_lookup_line_is_claimed_in_the_log(
    old: str, new: str, failure: bool, caplog: pytest.LogCaptureFixture
) -> None:
    del failure
    marker = "Opening drive...\n"
    for text, line in ((_dot37(), new), (_dot35(), old)):
        assert text.count(marker) == 1
        assert not _unrecognised(text.replace(marker, f"{marker}{line}\n"), caplog)


def test_a_missing_entry_no_longer_reads_as_an_error_line_under_a_zero_summary() -> (
    None
):
    """The health sentence of a clean rip of a disc AccurateRip lacks, both forms."""
    from platterpus.rip_health import error_line_count

    marker = "Opening drive...\n"
    for text, line in (
        (_dot37(), "AccurateRip has no entry for this disc."),
        (_dot35(), "Unable to get AccuRIP DB data: missing entry!"),
    ):
        log = parse_cyanrip_log(text.replace(marker, f"{marker}{line}\n"))
        assert error_line_count(log) == 0, line


@pytest.mark.parametrize(
    "line",
    [
        "No track had AccuRip entry, cannot find offset!",
        "No track has an AccurateRip entry, so the offset cannot be found.",
    ],
)
def test_the_offset_search_reads_its_no_entry_ending_in_both_forms(line: str) -> None:
    found = parse_found_offset(f"Searching for drive offset...\n{line}\n")
    assert found.gave_up == line
    decision = accept(found)
    assert decision.offset is None
    assert decision.reason.startswith("this disc is not in AccurateRip")
    assert is_ripper_error_line(line) is True


# --- S30: the two Ctrl-C lines ---------------------------------------------------------

_NEW_NOTICE: Final[str] = (
    "Stopping after this read; press Ctrl-C again to quit at once, which leaves the "
    "log unfinished."
)


def test_the_stop_notice_in_both_forms_is_a_notice_never_a_failure() -> None:
    """`.37`'s notice opens with `Stopping`, a forward-tolerance fatal prefix."""
    for line in ("Trying to quit", _NEW_NOTICE, f"{_NEW_NOTICE}\r"):
        assert ripper_line_wordings.is_quit_notice(line)
        assert is_ripper_error_line(line) is False
    for line in ("Force quitting", "Quitting at once; the log is not finished."):
        assert not ripper_line_wordings.is_quit_notice(line)
        assert is_ripper_error_line(line) is True


def test_the_unrequested_exit_quotes_the_notice_it_saw() -> None:
    text = describe_unrequested_exit(
        137, we_stopped_it=False, said_quit_notice=True, quit_notice=_NEW_NOTICE
    )
    assert f"It had printed '{_NEW_NOTICE}' first" in text
    assert "Trying to quit" not in text


def test_a_ripper_killed_from_outside_quotes_dot37s_notice(
    qapp: QApplication, tmp_path: Path
) -> None:
    del qapp
    handle = _FakeHandle(
        lines=["Ripping and encoding track 1, progress - 40.68%", _NEW_NOTICE],
        exit_code=137,
    )
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    worker.start_rip()
    hint = worker.failure_hint
    assert "stopped from outside Platterpus" in hint, hint
    assert _NEW_NOTICE in hint, hint
    # Not a fatal line: the hint does not open with the notice as a diagnosis.
    assert not hint.startswith("Stopping after"), hint


# --- S20: the cause and next step after a failed open ---------------------------------


@pytest.mark.parametrize(
    "lines",
    [
        # `cyanrip@a815ed3:src/cyanrip_main.c:721-723`
        ["No device specified and unable to get default device!",
         "libcdio found no CD drive; connect one, or name it with -d, for example "
         "-d /dev/sr0."],
        # `:731`, then `:332` and `:352`
        ["Unable to open device: /dev/sr0",
         "open(2) of /dev/sr0: Permission denied",
         "/dev/sr0 belongs to group cdrom, and this user is not in it."],
        # `:731`, then `:328-329`
        ["Unable to open device: /dev/sr0",
         "open(2) of /dev/sr0: succeeded, so the refusal is libcdio's (any lines "
         "above are its own)"],
        # `.38` (the fork's round 45 lap 9 S11): a `.toc` refused from another
        # folder, then its next step, `cyanrip@6366c078:src/cyanrip_main.c:1003`,
        # `:490-491`, then `:704-706`, filled in. Before the next step's row in
        # `ripper_line_wordings`, it matched no fatal pattern and was dropped
        # from the hint the person reads.
        ["Unable to open device: /home/me/images/disc.toc",
         "open(2) of /home/me/images/disc.toc: succeeded, so the refusal is "
         "libcdio's (any lines above are its own)",
         "libcdio opens the files a .toc names relative to the current folder, not "
         "the .toc's own: change to /home/me/images, then run cyanrip again with "
         "-d disc.toc."],
    ],
)  # fmt: skip
def test_the_open_failure_is_shown_in_cyanrips_own_sentences(
    qapp: QApplication, tmp_path: Path, lines: list[str]
) -> None:
    del qapp
    for line in lines:
        assert is_ripper_error_line(line), line
    handle = _FakeHandle(lines=lines, exit_code=74, build_tag=_WITH_CLASSES_TAG)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    worker.start_rip()
    hint = worker.failure_hint
    assert hint.startswith(lines[0]), hint
    for line in lines[1:]:
        assert line in hint, hint


def test_the_open_failure_alone_reads_as_before(
    qapp: QApplication, tmp_path: Path
) -> None:
    """`.35` prints the first line only: the hint is that line, as it always was."""
    del qapp
    handle = _FakeHandle(
        lines=["Unable to open device: /dev/sr0"],
        exit_code=74,
        build_tag=_WITH_CLASSES_TAG,
    )
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    worker.start_rip()
    assert worker.failure_hint.startswith("Unable to open device: /dev/sr0 — The disc")


def test_the_toc_next_step_is_a_diagnostic_kept_whole() -> None:
    """`.38`'s `.toc` hint (round 45 lap 9 S11) is an open failure's cause, read
    whole whatever the folder and name hold, and nothing else is taken for it."""
    line = (
        "libcdio opens the files a .toc names relative to the current folder, not "
        "the .toc's own: change to /media/a b, c/x, then run cyanrip again with "
        "-d my disc.toc."
    )
    assert ripper_line_wordings.is_open_failure_cause(line)
    assert (
        ripper_line_wordings.kind_of(line + "\n")
        == ripper_line_wordings.KIND_DIAGNOSTIC
    )
    assert is_ripper_error_line(line)
    # Indented (an echoed copy) and a reworded tail are not this line.
    assert not ripper_line_wordings.is_open_failure_cause("  " + line)
    assert not ripper_line_wordings.is_open_failure_cause(line.removesuffix("."))


# --- S33 and lap 5 S6: the overwrite refusal, exit 64 ---------------------------------

_ADVICE: Final[str] = (
    "Pass --overwrite-existing to replace it, or choose another folder with -D."
)


@pytest.mark.parametrize(
    "stage",
    ["nothing was read", "no track was read", "the rip stops at this track",
     "the rip stops here"],
)  # fmt: skip
def test_each_stage_of_the_overwrite_refusal_is_read(stage: str) -> None:
    line = f"o/01 - Track.flac already exists and this rip would overwrite it; {stage}. {_ADVICE}"
    refusal = ripper_line_wordings.overwrite_refusal(line)
    assert refusal is not None
    assert (refusal.path, refusal.stage, refusal.sentence) == (
        "o/01 - Track.flac",
        stage,
        line,
    )
    assert is_ripper_error_line(line) is True
    assert ripper_line_wordings.overwrite_refusal(line.replace(" -D.", " -X.")) is None


def test_an_overwrite_refusal_is_a_refusal_with_its_sentence_shown(
    qapp: QApplication, tmp_path: Path
) -> None:
    del qapp
    line = f"o/reference.log already exists and this rip would overwrite it; nothing was read. {_ADVICE}"
    handle = _FakeHandle(lines=[line], exit_code=64, build_tag=_WITH_CLASSES_TAG)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    worker.start_rip()
    hint = worker.failure_hint
    assert hint.startswith(line), hint
    assert OVERWRITE_REFUSED_SENTENCE in hint, hint
    assert "refused an argument" not in hint, hint


def test_the_refusal_sentence_needs_both_the_class_and_the_line() -> None:
    said = explain_failed_exit(
        64, _WITH_CLASSES_TAG, we_stopped_it=False, overwrite_refused=True
    )
    assert said == OVERWRITE_REFUSED_SENTENCE
    plain = explain_failed_exit(64, _WITH_CLASSES_TAG, we_stopped_it=False)
    assert "refused an argument" in plain
    # 74 is the disc or drive whatever the output said.
    assert "disc or the drive failed" in explain_failed_exit(
        74, _WITH_CLASSES_TAG, we_stopped_it=False, overwrite_refused=True
    )


# --- S23: `Output folder:` ------------------------------------------------------------


def test_the_output_folder_is_read_from_dot37_and_absent_from_dot35() -> None:
    assert "Output folder:  o\n" in _dot37()
    assert parse_cyanrip_log(_dot37()).output_folders == ("o",)
    assert parse_cyanrip_log(_dot35()).output_folders == ()


def test_each_formats_folder_is_kept_in_order(caplog: pytest.LogCaptureFixture) -> None:
    text = _dot37().replace(
        "Output folder:  o\n",
        "Output folder:  o/Album [FLAC]\nOutput folder:  o/Album [MP3]\n",
    )
    assert parse_cyanrip_log(text).output_folders == ("o/Album [FLAC]", "o/Album [MP3]")
    assert not _unrecognised(text, caplog)


# --- S29: the naming-scheme warning --------------------------------------------------

_NAMING: Final[str] = (
    'Naming scheme: {label} has no value in this rip\'s tags, so it is written as "label".'
)


def test_the_naming_warning_is_parsed_as_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    assert ripper_line_wordings.kind_of(_NAMING) == ripper_line_wordings.KIND_WARNING
    assert is_ripper_error_line(_NAMING) is False
    marker = "Tracks to rip:"
    text = _dot37()
    index = text.index(marker)
    with_warning = f"{text[:index]}{_NAMING}\n{text[index:]}"
    assert parse_cyanrip_log(with_warning).naming_scheme_warnings == ("label",)
    assert not _unrecognised(with_warning, caplog)
    assert parse_cyanrip_log(_dot37()).naming_scheme_warnings == ()


def test_the_rip_worker_shows_the_naming_warning_with_the_rips_messages(
    qapp: QApplication, tmp_path: Path
) -> None:
    del qapp
    diagnostics.clear()
    handle = _FakeHandle(lines=[_NAMING], exit_code=0)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    worker.start_rip()
    assert "ripper.warning" in diagnostics.default_log().codes()
    assert "ripper.fatal_message" not in diagnostics.default_log().codes()
    diagnostics.clear()


# --- lap 5 S5: `Tray lock:` -----------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "state", "sense"),
    [
        ("held by cyanrip (--lock-tray)", notes.TRAY_LOCK_HELD, None),
        ("not held: the drive refused it (sense key 5h, ASC 24h, ASCQ 00h)",
         notes.TRAY_LOCK_NOT_HELD, (5, 0x24, 0)),
        ("not held: the drive refused it (sense f0 00 05 00)",
         notes.TRAY_LOCK_NOT_HELD, None),
        ('not held: libcdio returned "driver I/O error", with no sense data',
         notes.TRAY_LOCK_NOT_HELD, None),
        ('not held: libcdio returned "driver I/O error" (sense data not read on '
         'this platform)', notes.TRAY_LOCK_NOT_HELD, None),
        ("not held: a disc image has no tray", notes.TRAY_LOCK_NOT_HELD, None),
        ("locked, probably", notes.TRAY_LOCK_UNRECOGNISED, None),
    ],
)  # fmt: skip
def test_each_tray_lock_form(
    value: str, state: str, sense: tuple[int, int, int] | None
) -> None:
    lock = notes.read_tray_lock(value)
    assert lock.state == state
    if state == notes.TRAY_LOCK_NOT_HELD:
        assert lock.reason == value.removeprefix("not held: ")
    got = (lock.sense_key, lock.asc, lock.ascq)
    assert got == (sense if sense is not None else (None, None, None))


def test_the_tray_lock_row_is_read_in_the_header(
    caplog: pytest.LogCaptureFixture,
) -> None:
    row = "Recordable:     unknown (image)\n"
    text = _dot37()
    assert text.count(row) == 1
    locked = text.replace(
        row, f"{row}Tray lock:      not held: a disc image has no tray\n"
    )
    parsed = parse_cyanrip_log(locked)
    assert parsed.tray_lock.state == notes.TRAY_LOCK_NOT_HELD
    assert parsed.tray_lock.reason == "a disc image has no tray"
    assert not _unrecognised(locked, caplog)
    assert parse_cyanrip_log(text).tray_lock.state == notes.TRAY_LOCK_NOT_PRESENT


def test_a_tray_lock_not_released_is_a_warning_not_a_failure() -> None:
    line = (
        'Unable to release the tray lock: libcdio returned "driver I/O error"; the '
        "tray may stay shut until the drive is closed or reset"
    )
    assert ripper_line_wordings.kind_of(line) == ripper_line_wordings.KIND_WARNING
    assert is_ripper_error_line(line) is False


# --- S17 and lap 5 S8: `C2 errors:` under --read-c2 ----------------------------------


def test_the_read_c2_header_line_is_its_own_state(
    caplog: pytest.LogCaptureFixture,
) -> None:
    new = "read with each sector (--read-c2); positions in the --diagnostics record"
    assert c2_declaration.c2_declaration_state(new) == (
        c2_declaration.C2_READ_WITH_EACH_SECTOR,
        "--read-c2",
    )
    assert c2_declaration.c2_used(new) is None  # read, never used: not EAC's Yes
    row = "C2 errors:      unknown (image)\n"
    text = _dot37()
    assert text.count(row) == 1
    parsed = parse_cyanrip_log(text.replace(row, f"C2 errors:      {new}\n"))
    assert parsed.ripping_info.c2_declared == c2_declaration.C2_READ_WITH_EACH_SECTOR
    # Without the flag the line is unchanged in both builds.
    for log in (_dot37(), _dot35()):
        assert (
            parse_cyanrip_log(log).ripping_info.c2_declared == c2_declaration.C2_UNKNOWN
        )


# --- S35: the retry line ---------------------------------------------------------------


@pytest.mark.parametrize(
    "line",
    [
        "Retrying in 5 seconds (attempt 1 out of 3)...",
        "Retrying in 5 seconds (attempt 1 of 3; -N skips MusicBrainz)...",
    ],
)
def test_the_retry_line_is_no_failure_in_either_form(line: str) -> None:
    """Never printed under `-N`, and read by nothing; neither form is a fatal."""
    assert is_ripper_error_line(line) is False


# --- S16 as lap 5 S9 amends it: `cyanrip-diagnostics/15` ------------------------------


def test_the_dot37_record_says_no_read_failed_and_no_c2_was_read() -> None:
    reading = parse_isrcs(_DOT37_RECORD.read_text(encoding="utf-8"))
    for track in reading.tracks:
        assert track.drive_reads.failed.state == "read"
        assert track.drive_reads.failed.reads == ()
        assert track.drive_reads.failed.dropped_by_ripper == 0
        assert track.drive_reads.c2.state == "not_stated"
    rows = report_block(reading)["tracks"]
    assert [row["failed_reads"] for row in rows] == [[], [], []]
    assert [row["c2_reads"] for row in rows] == [None, None, None]
    assert findings(rows) == []


def test_a_dot35_record_has_no_failed_reads_key_and_says_so() -> None:
    reading = parse_isrcs(_DOT35_RECORD.read_text(encoding="utf-8"))
    for track in reading.tracks:
        assert track.drive_reads.failed.state == "not_present"
        assert track.drive_reads.c2.state == "not_present"
    assert all(row["failed_reads"] is None for row in report_block(reading)["tracks"])


def _record_with(**track_one: object) -> str:
    data = json.loads(_DOT37_RECORD.read_text(encoding="utf-8"))
    data["rip"]["track_state"][0].update(track_one)
    return json.dumps(data)


def test_failed_reads_and_c2_reads_reach_the_report() -> None:
    """Each entry shape the fork's lap 5 S9 gives: SPC fixed sense, no sense, and a
    sense in neither SPC form (`cyanrip@a815ed3:src/diagnostics.c:426-459`)."""
    text = _record_with(
        failed_reads=[
            {"lsn": 83430, "sectors": 27, "sense": "70000300000000180000000011050000",
             "sense_key": 3, "asc": 17, "ascq": 5},
            {"lsn": 83457, "sectors": 13, "sense": None,
             "sense_reason": "libcdio returned none"},
            {"lsn": 83470, "sectors": 1, "sense": "f000", "sense_key": None,
             "asc": None, "ascq": None},
        ],
        failed_reads_dropped=2,
        c2_reads=[{"lsn": 83430, "sectors": 1, "flagged": [14, 15, 16],
                   "flagged_total": 3}],
        c2_reads_dropped=0,
        c2_refused_reads=1,
    )  # fmt: skip
    row = report_block(parse_isrcs(text))["tracks"][0]
    failed = row["failed_reads"]
    assert failed is not None and len(failed) == 3
    assert failed[0]["sense_key"] == 3 and failed[0]["asc"] == 0x11
    assert failed[1]["sense"] is None
    assert failed[1]["sense_reason"] == "libcdio returned none"
    assert failed[2]["sense"] == "f000" and failed[2]["sense_key"] is None
    assert all(entry["complete"] for entry in failed)
    assert row["failed_reads_dropped"] == 2
    assert row["c2_reads"] == [
        {"lsn": 83430, "sectors": 1, "flagged_listed": 3, "flagged_total": 3,
         "complete": True}
    ]  # fmt: skip
    assert row["c2_refused_reads"] == 1
    found = findings(report_block(parse_isrcs(text))["tracks"])
    assert [code for code, _ in found] == [ISSUE_FAILED_READS]
    sentence = found[0][1]
    assert "track 1: the drive failed 5 read(s)" in sentence
    assert "83430, 83457, 83470" in sentence
    assert "key 3h, ASC 11h, ASCQ 05h" in sentence
    assert "not one drive command" in sentence


def test_the_report_carries_failed_reads_as_an_info_issue(tmp_path: Path) -> None:
    from platterpus.rip_report import build_report

    disc_block = {
        "error_positions": report_block(
            parse_isrcs(_record_with(failed_reads=[{"lsn": 10, "sectors": 1,
                "sense": None, "sense_reason": "libcdio returned none"}]))
        )
    }  # fmt: skip
    report = build_report(parse_cyanrip_log(_dot37()), disc=disc_block)
    issues = [i for i in report["issues"] if i["code"] == ISSUE_FAILED_READS]
    assert len(issues) == 1 and issues[0]["severity"] == "info"


def test_a_list_past_the_forks_bound_keeps_its_head_and_tail() -> None:
    entries = [
        {"lsn": n, "sectors": 1, "sense": None, "sense_reason": "libcdio returned none"}
        for n in range(70)
    ]
    reads = parse_failed_reads({"failed_reads": entries, "failed_reads_dropped": 0})
    assert len(reads.reads) == 64 and reads.not_kept == 6
    assert [r.lsn for r in reads.reads][31:33] == [31, 38]


@pytest.mark.parametrize(
    ("row", "state"),
    [
        ({}, "not_present"),
        ({"failed_reads": None, "failed_reads_dropped": None}, "not_stated"),
        ({"failed_reads": "x"}, "unrecognised"),
        ({"failed_reads": [1, {"lsn": "a"}]}, "read"),
    ],
)
def test_each_failed_reads_state(row: dict[str, object], state: str) -> None:
    reads = parse_failed_reads(row)
    assert reads.state == state
    if state == "read":
        assert reads.not_read == 1 and not reads.reads[0].complete


def test_c2_reads_null_is_a_track_not_read_with_c2() -> None:
    c2 = parse_c2_reads({"c2_reads": None, "c2_reads_dropped": None,
                         "c2_refused_reads": None})  # fmt: skip
    assert c2.state == "not_stated" and c2.refused_reads is None


# --- never raises ----------------------------------------------------------------------

_JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=20),
    lambda children: (
        st.lists(children, max_size=5)
        | st.dictionaries(st.text(max_size=12), children, max_size=5)
    ),
    max_leaves=25,
)
_KEYS = st.sampled_from(
    ["failed_reads", "failed_reads_dropped", "c2_reads", "c2_reads_dropped",
     "c2_refused_reads", "lsn", "sense", "number"]
)  # fmt: skip


@given(st.text(max_size=600))
def test_the_line_readers_never_raise(line: str) -> None:
    ripper_line_wordings.classify(line)
    ripper_line_wordings.kind_of(line)
    ripper_line_wordings.is_quit_notice(line)
    ripper_line_wordings.is_open_failure_cause(line)
    ripper_line_wordings.overwrite_refusal(line)
    ripper_line_wordings.naming_scheme_tag(line)
    notes.read_tray_lock(line)
    notes.read_output_folder(line)
    notes.read_naming_warning(line)
    is_ripper_error_line(line)


@given(st.dictionaries(_KEYS, _JSON, max_size=6))
def test_the_record_readers_never_raise(row: dict[str, object]) -> None:
    reads = parse_track_drive_reads(row)
    assert reads.failed.state in {"read", "not_stated", "not_present", "unrecognised"}
    findings([row, {"failed_reads": row.get("failed_reads"), "number": 1}])


@given(_JSON)
def test_findings_never_raise(rows: object) -> None:
    findings(rows)
