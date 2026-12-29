"""TASKS R405, KDD-53: output of the ripper we did not recognise is counted, kept and said.

The audit of 2026-12-21 read the report path as a stranger with an untested drive
would meet it. Two new drive-style lines put into a fixture log left the parsed
result identical, recorded no diagnostic and reached no report: the parser counted
them into one DEBUG line, which a normal rip's app log does not keep, and
``ripper.parse_degraded`` was in ``diagnostics.KNOWN_CODES`` and never recorded.

These tests hold the build through the real code paths: the parser's count and
sample (``parsers/cyanrip_unclaimed.py``), Platterpus's own addendum kept out of
it, the report's ``log_parse`` fields (schema v57), the info diagnostic
(``unrecognised_output.py``), and the real finish handler recording it once and
writing the count into the report on disk.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Final

import pytest
from conftest import stop_window_threads
from PySide6.QtWidgets import QApplication
from test_kept_tracks import _CANCELLED_LOG
from test_ui_main_window import _make_window

from platterpus import diagnostics, rip_addendum, rip_report, unrecognised_output
from platterpus.parsers import cyanrip_unclaimed
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.parsers.rip_log import RipLog

_FIXTURES: Final[Path] = Path(__file__).resolve().parent / "fixtures"
_REFERENCE: Final[Path] = _FIXTURES.parents[1] / "output_reference"
_GOLDEN: Final[Path] = _FIXTURES / "cyanrip_fork_golden_reference_r44_dot37.log"

#: Two lines shaped like a drive fact cyanrip might print for a drive we have
#: never had: column 0, a label, a value. No rule reads either.
_NEW_LINES: Final[tuple[str, str]] = (
    "Laser power:    nominal (firmware 1.02)",
    "Spindle mode:   CAV, 48x",
)


def _with_new_lines(text: str, after: str) -> str:
    """``text`` with :data:`_NEW_LINES` put in after the first line starting ``after``."""
    lines = text.splitlines(keepends=True)
    at = next(i for i, line in enumerate(lines) if line.startswith(after)) + 1
    return "".join([*lines[:at], *(f"{line}\n" for line in _NEW_LINES), *lines[at:]])


@pytest.fixture(autouse=True)
def _clean_collector() -> Iterator[None]:
    diagnostics.clear()
    yield
    diagnostics.clear()


# --- the parser: counted and kept, nothing else changed ---------------------------


def test_two_new_drive_lines_are_counted_and_kept_and_change_nothing_else() -> None:
    """The audit's reproduction: before R405 the two parses were EQUAL."""
    text = _GOLDEN.read_text(encoding="utf-8")
    plain = parse_cyanrip_log(text)
    # The premise: the committed log reads whole, so a count is the new lines'.
    assert plain.unrecognised_lines_total == 0, plain.unrecognised_lines
    changed = parse_cyanrip_log(_with_new_lines(text, "Offset:"))
    assert changed.unrecognised_lines_total == 2
    assert changed.unrecognised_lines == _NEW_LINES
    before, after = dataclasses.asdict(plain), dataclasses.asdict(changed)
    assert sorted(k for k in before if before[k] != after[k]) == [
        "unrecognised_lines",
        "unrecognised_lines_total",
    ]


#: A track's block, at a place in it: the row above, and what follows. Neither row is
#: cyanrip's; the first is where `.43`'s ``Filled in:`` goes.
@pytest.mark.parametrize(
    ("after", "row"),
    [
        ("    Frames:", "    Laser retries: 4 of 225 frames"),
        ("  EAC CRC32:", "  Sector health: 99 of 100 good"),
        ("  EAC CRC32:", "  Sector health:"),
    ],
)
def test_a_new_row_of_a_tracks_own_block_is_counted_too(after: str, row: str) -> None:
    """TASKS R527: until then an indented row nobody read was passed over in silence."""
    lines = _GOLDEN.read_text(encoding="utf-8").splitlines(keepends=True)
    first = next(i for i, line in enumerate(lines) if line.startswith("Track 1 "))
    at = next(i for i in range(first, len(lines)) if lines[i].startswith(after)) + 1
    changed = parse_cyanrip_log("".join([*lines[:at], f"{row}\n", *lines[at:]]))
    assert changed.unrecognised_lines == (row,)
    assert changed.unrecognised_lines_total == 1


@pytest.mark.parametrize(
    ("after", "row"),
    [
        ("  Metadata:", "    LASER RETRIES:                 a tag anyone can write"),
        ("  File(s):", "    /music/Laser retries: 4.flac"),
        ("    Frames:", "\t\ta library's own message: with a colon"),
    ],
)
def test_what_is_not_the_rippers_own_row_is_not_counted(after: str, row: str) -> None:
    lines = _GOLDEN.read_text(encoding="utf-8").splitlines(keepends=True)
    first = next(i for i, line in enumerate(lines) if line.startswith("Track 1 "))
    at = next(i for i in range(first, len(lines)) if lines[i].startswith(after)) + 1
    changed = parse_cyanrip_log("".join([*lines[:at], f"{row}\n", *lines[at:]]))
    assert changed.unrecognised_lines_total == 0, changed.unrecognised_lines


def test_no_real_log_has_a_track_row_we_do_not_know() -> None:
    """The list of what is skimmed is whole: else every rip would be flagged.

    On 2026-12-29 it was also held to 675 logs, those kept as evidence among them.
    """
    read, unknown = 0, []
    for path in sorted((*_FIXTURES.rglob("*.log"), *_REFERENCE.rglob("*.log"))):
        text = path.read_text(encoding="utf-8", errors="replace")
        if not text.startswith("cyanrip"):
            continue
        read += 1
        lines = parse_cyanrip_log(text).unrecognised_lines
        unknown += [f"{path.name}: {ln}" for ln in lines if ln[:1].isspace()]
    assert read >= 60, f"floor: {read} logs"
    assert unknown == []


def test_platterpus_own_addendum_is_not_counted_as_the_rippers() -> None:
    """Measured on the round-32 whole-disc log: 17 of our own addendum lines read
    as unrecognised. The finish handler parses every log with its addendum
    (``rip_addendum.read_log_with_addendum``), so every auto-fixed rip would
    have been flagged for our own sentences."""
    text = _GOLDEN.read_text(encoding="utf-8")
    addendum = rip_addendum.render_addendum(
        "accuraterip",
        [rip_addendum.SupersededTrack(number=3, filename="03.flac", crc="0A1B2C3D")],
    )
    assert addendum.startswith("=" * 72 + "\n" + rip_addendum.ADDENDUM_MARKER)
    joined = rip_addendum.with_addendum(text, "x.log", extra=addendum)
    assert parse_cyanrip_log(joined).unrecognised_lines_total == 0
    # And a line of cyanrip's own before it still counts: only the rule that
    # opens the addendum is ours, not every rule line.
    ruled = rip_addendum.with_addendum(
        _with_new_lines(text, "Offset:") + "=" * 40 + "\n", "x.log", extra=addendum
    )
    parsed = parse_cyanrip_log(ruled)
    assert parsed.unrecognised_lines_total == 3, parsed.unrecognised_lines
    assert parsed.unrecognised_lines[-1] == "=" * 40


def test_the_parsers_marker_is_the_addendum_modules_own() -> None:
    """Two spellings of one line; a rewording in one would count our text again."""
    assert cyanrip_unclaimed.ADDENDUM_MARKER == rip_addendum.ADDENDUM_MARKER


def test_head_and_tail_are_kept_with_the_gap_counted() -> None:
    lines = [f"Unknown row {n:02d}: value" for n in range(25)]
    parsed = parse_cyanrip_log("cyanrip 0.9.4\n" + "\n".join(lines) + "\n")
    assert parsed.unrecognised_lines_total == 25
    assert parsed.unrecognised_lines == (*lines[:10], *lines[-10:])
    shown = unrecognised_output.sample_with_elision(parsed)
    assert shown == [*lines[:10], "… [5 line(s) omitted] …", *lines[-10:]]


def test_a_kept_line_is_bounded_and_screened() -> None:
    """Storage and display: a NUL is shown as an escape, a huge line is cut with
    its middle counted. The parser read the raw line."""
    huge = "Huge row: " + "x" * 5000
    parsed = parse_cyanrip_log(f"cyanrip 0.9.4\nOdd\x00row: 1\n{huge}\n")
    first, second = parsed.unrecognised_lines
    assert first == "Odd\\x00row: 1"
    assert len(second) < 300 and "character(s) omitted" in second, second


# --- the report and the diagnostic ------------------------------------------------


def test_the_report_carries_the_count_and_the_sample() -> None:
    text = _with_new_lines(_GOLDEN.read_text(encoding="utf-8"), "Offset:")
    report = rip_report.build_report(parse_cyanrip_log(text))
    assert report["schema_version"] == rip_report.REPORT_SCHEMA_VERSION >= 57
    block = report["log_parse"]
    assert block["unrecognised_lines"] == 2
    assert block["unrecognised_sample"] == list(_NEW_LINES)
    # A log no parser counted says so: null, never "none".
    legacy = rip_report.build_report(RipLog())["log_parse"]
    assert legacy["unrecognised_lines"] is None
    assert legacy["unrecognised_sample"] == []


def test_recording_is_info_names_the_lines_and_records_nothing_for_none() -> None:
    text = _with_new_lines(_GOLDEN.read_text(encoding="utf-8"), "Offset:")
    item = unrecognised_output.record(parse_cyanrip_log(text), log_path="/x/a.log")
    assert item is not None
    assert (item.severity, item.code, item.tool) == (
        "info",
        "ripper.parse_degraded",
        "cyanrip",
    )
    assert "not a rip failure" in item.message
    assert "2 line(s)" in item.message
    for line in _NEW_LINES:
        assert line in item.detail, item.detail
    assert "/x/a.log" in item.detail
    diagnostics.clear()
    clean = parse_cyanrip_log(_GOLDEN.read_text(encoding="utf-8"))
    assert unrecognised_output.record(clean) is None
    assert unrecognised_output.record(RipLog()) is None
    assert diagnostics.default_log().items() == ()


# --- the window: the real finish handler records once and writes the report -------


@pytest.fixture()
def teardown_threads(qapp: QApplication) -> Iterator[Any]:
    """Windows made by the test, their threads joined before the next test."""
    created: list[Any] = []

    def factory(**kwargs: Any) -> Any:
        window = _make_window(qapp, **kwargs)
        created.append(window)
        return window

    yield factory
    for window in created:
        stop_window_threads(window)
        window.deleteLater()


def test_a_finished_rip_records_its_unrecognised_lines_once_and_reports_them(
    teardown_threads: Any,
    tmp_path: Path,
    qapp: QApplication,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The work, not the request: the report ON DISK after the real finish
    handler carries the count, and the collector holds one info item."""
    from platterpus import report_writer
    from platterpus.workers.rip_worker import RipParameters

    album = tmp_path / "rips" / "Platterpus Acceptance" / "cancel me"
    album.mkdir(parents=True)
    # Not audio: rule #8 keeps audio out of tests.
    (album / "01 - Roxanne.flac").write_bytes(b"not audio: a stand-in file")
    log_file = album / "cancel me.log"
    log_file.write_text(
        _with_new_lines(_CANCELLED_LOG, "Tracks to rip:"), encoding="utf-8"
    )

    window = teardown_threads()
    for name in (
        "_start_post_rip_processing",
        "_start_flac_verify",
        "_start_ctdb_verify",
    ):
        monkeypatch.setattr(window, name, lambda *a, **k: None)
    window._open_post_rip_record()
    window._active_rip_params = RipParameters(
        drive="/dev/sr0",
        release_id="",
        output_dir=tmp_path / "rips",
        track_template="",
        unknown=True,
    )
    window._rip_cancelled = True
    window._force_stop_timer.stop()

    window._on_rip_finished(False, str(log_file))
    thread = window._checksums_thread
    if thread is not None:
        thread.join(timeout=10)
        assert not thread.is_alive()
    qapp.processEvents()
    window._flush_rip_report(wait=True)
    assert report_writer.writer().flush(30.0)

    recorded = [
        item
        for item in diagnostics.default_log().items()
        if item.code == "ripper.parse_degraded"
    ]
    assert len(recorded) == 1, recorded
    assert recorded[0].severity == "info"
    report = json.loads(
        (album / "cancel me.platterpus.json").read_text(encoding="utf-8")
    )
    assert report["log_parse"]["unrecognised_lines"] == 2
    assert report["log_parse"]["unrecognised_sample"] == list(_NEW_LINES)
    assert "ripper.parse_degraded" in report["diagnostics"]["codes"]
