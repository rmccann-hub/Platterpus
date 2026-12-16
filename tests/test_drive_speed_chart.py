"""The drive-speed history, read run by run and charted (TASKS R315).

Help → Report this drive and every test bundle chart the drive's read-speed cap,
per probe and per run, with the disc and the restarts marked, beside the numbers;
status never by colour alone. Each test here holds one promise of that:

* the reading (``drive_speed_runs``): runs, changes and what lay between them;
* the chart says each mark in a shape and in words, not only in colour, and
  carries every number in its description;
* it never raises on any history (a parser of what a file on disk holds), and
  draws the same bytes from the same history;
* a test bundle carries it, and Report this drive copies the numbers and shows
  the chart, drawn again when the theme changes.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus import drive_speed_chart as chart
from platterpus import drive_speed_runs as runs_mod
from platterpus.drive_speed_compare import HISTORY_FILE_NAME, Probe, append_history
from platterpus.drive_speed_state import LinkState, SpeedCap


def _probe(
    at: str,
    cap: float | None,
    *,
    boot: str | None = "boot-1",
    disc: str = "disc-a",
    run: str = "",
    label: str = "probe",
) -> Probe:
    kb = round(cap * 176.4) if cap is not None else None
    return Probe(
        label, at, 7, boot, disc, SpeedCap(max_read_kb=kb), LinkState("ata2"), "", run
    )


def _history() -> list[Probe]:
    """Three runs: 14x, then 40x after a restart with another disc, then a probe
    that read nothing and a 14x within the same run."""
    return [
        _probe("2026-11-24T08:00:00+00:00", 14.0, run="r1", label="capstart"),
        _probe("2026-11-24T09:00:00+00:00", 14.0, run="r1", label="end"),
        _probe(
            "2026-11-25T08:00:00+00:00",
            40.0,
            boot="boot-2",
            disc="disc-b",
            run="r2",
            label="capstart",
        ),
        _probe(
            "2026-11-25T09:00:00+00:00", None, boot="boot-2", run="r2", label="idle1"
        ),
        _probe("2026-11-25T10:00:00+00:00", 14.0, boot="boot-2", run="r2", label="end"),
    ]


# --- The reading ---------------------------------------------------------------


def test_runs_are_the_runs_the_probes_name() -> None:
    runs = runs_mod.group_runs(_history())
    assert [len(r.probes) for r in runs] == [2, 3]
    assert all(r.recorded for r in runs)


def test_probes_saved_before_runs_were_recorded_are_grouped_by_gap_and_boot() -> None:
    old = [
        _probe("2026-11-01T08:00:00+00:00", 14.0),
        _probe("2026-11-01T12:00:00+00:00", 14.0),  # 4 h later: the same run
        _probe("2026-11-01T20:00:00+00:00", 14.0),  # 8 h later: a new run
        _probe("2026-11-01T21:00:00+00:00", 14.0, boot="boot-9"),  # restarted
    ]
    runs = runs_mod.group_runs(old)
    assert [len(r.probes) for r in runs] == [2, 1, 1]
    assert not any(r.recorded for r in runs)
    assert "grouped by time" in runs_mod.table_lines(runs, {})[0]


def test_each_change_says_where_it_happened_and_what_lay_between() -> None:
    found = runs_mod.changes(runs_mod.group_runs(_history()))
    assert [(c.from_x, c.to_x) for c in found] == [(14.0, 40.0), (40.0, 14.0)]
    across, within = found
    assert across.between_runs and across.restarted and across.disc_changed
    assert not within.between_runs and within.restarted is False
    # A boot nobody read is "not determined", never "no restart".
    unknown = runs_mod.changes(
        runs_mod.group_runs(
            [
                _probe("2026-11-24T08:00:00+00:00", 14.0, run="a", boot=None),
                _probe("2026-11-25T08:00:00+00:00", 40.0, run="b"),
            ]
        )
    )
    assert unknown[0].restarted is None


def test_the_title_states_the_finding_in_words() -> None:
    runs = runs_mod.group_runs(_history())
    title = runs_mod.takeaway(runs, runs_mod.changes(runs))
    assert title == (
        "The drive's read-speed cap was 14.0x or 40.0x (5 probes over 2 runs); "
        "it changed 2 times, 1 of them across a restart"
    )
    steady = runs_mod.group_runs([_probe("2026-11-24T08:00:00+00:00", 14.0)])
    assert "was 14.0x in every probe" in runs_mod.takeaway(steady, [])
    assert runs_mod.takeaway([], []).startswith("No probe")


def test_a_long_history_shows_its_newest_whole_runs_within_the_limits() -> None:
    many = [
        _probe(f"2026-11-{day:02d}T0{n}:00:00+00:00", 14.0, run=f"r{day}")
        for day in range(1, 21)
        for n in range(5)
    ]
    shown = runs_mod.newest(runs_mod.group_runs(many))
    assert len(shown) <= runs_mod.MAX_RUNS
    assert sum(len(r.probes) for r in shown) <= runs_mod.MAX_PROBES
    assert shown[-1].probes[-1] is many[-1], "the newest run is always shown"


# --- The chart -----------------------------------------------------------------


def _svg_root(svg: str) -> ET.Element:
    return ET.fromstring(svg.split("-->\n", 1)[1])  # noqa: S314 — our own text, not untrusted input


def _texts(svg: str) -> list[str]:
    return [
        t.text or "" for t in _svg_root(svg).iter("{http://www.w3.org/2000/svg}text")
    ]


def test_every_mark_is_said_in_a_shape_and_in_words_not_in_colour_alone() -> None:
    svg = chart.chart_svg(_history())
    texts = _texts(svg)
    assert "14x → 40x" in texts and "40x → 14x" in texts, "a change says its values"
    assert "↻ restart" in texts, "a restart is named, not only drawn"
    assert "×" in texts, "a probe that read no cap is marked"
    assert {"A", "B"} <= set(texts), "each probe's disc is lettered"
    assert svg.count("<polygon") >= 2, "a change is a diamond, a shape of its own"
    assert 'stroke-dasharray="6 4"' in svg, "a restart is a dashed line"
    assert any(
        t.startswith("The drive's read-speed cap was 14.0x or 40.0x") for t in texts
    )


def test_the_description_carries_every_number_the_chart_draws() -> None:
    svg = chart.chart_svg(_history())
    desc = _svg_root(svg).find("{http://www.w3.org/2000/svg}desc")
    assert desc is not None and desc.text is not None
    for words in ("capstart", "14.0x", "40.0x", "cap not read", "Disc B: disc-b"):
        assert words in desc.text
    assert "Changed 14.0x to 40.0x" in desc.text and "across a restart" in desc.text


def test_the_same_history_draws_the_same_bytes() -> None:
    assert chart.chart_svg(_history()) == chart.chart_svg(list(_history()))


def test_an_empty_history_says_so_and_why() -> None:
    svg = chart.chart_svg([], "no drive-speed-history.jsonl in platterpus")
    texts = " ".join(_texts(svg))
    assert "No probe of the drive's read-speed cap has been recorded yet" in texts
    assert "no drive-speed-history.jsonl" in texts


_TEXT = st.text(max_size=40)
_PROBES = st.lists(
    st.builds(
        Probe,
        label=_TEXT,
        at=st.one_of(_TEXT, st.datetimes().map(lambda d: d.isoformat())),
        line=st.integers(-5, 10_000),
        boot_id=st.one_of(st.none(), _TEXT),
        disc_id=_TEXT,
        cap=st.builds(
            SpeedCap, max_read_kb=st.one_of(st.none(), st.integers(-10, 100_000))
        ),
        link=st.builds(LinkState, port=st.one_of(st.none(), _TEXT)),
        source=_TEXT,
        run=_TEXT,
    ),
    max_size=40,
)


@settings(max_examples=60, deadline=None)
@given(_PROBES)
def test_charting_any_history_never_raises_and_is_well_formed(
    probes: list[Probe],
) -> None:
    svg = chart.chart_svg(probes)
    assert _svg_root(svg).tag.endswith("svg")
    assert chart.chart_text(probes)


# --- Where it is shown -------------------------------------------------------------


def test_the_history_is_read_from_the_log_folder_or_says_why_not(
    tmp_path: Path,
) -> None:
    probes, why = chart.saved_probes(tmp_path)
    assert probes == [] and HISTORY_FILE_NAME in why
    assert append_history(tmp_path / HISTORY_FILE_NAME, _history()) == ""
    probes, why = chart.saved_probes(tmp_path)
    assert probes == _history() and why == ""


def test_a_test_bundle_carries_the_chart_of_its_history(tmp_path: Path) -> None:
    from datetime import UTC, datetime

    from platterpus import run_bundle_records as rbr

    log = tmp_path / "log.txt"
    log.write_text("", encoding="utf-8")
    append_history(tmp_path / HISTORY_FILE_NAME, _history())
    records = rbr.gather(
        report=object(),
        diagnostics="d",
        components="c",
        settings="s",
        windows_to_front="w",
        log_path=log,
        config_path=None,
        run_dir=None,
        device="",
    )
    late = rbr.late_records(
        [], records, sources_head="HEAD", album_dirs=[], until=datetime.now(tz=UTC)
    )
    assert late[chart.CHART_FILE_NAME] == chart.chart_svg(_history())
    assert f"{chart.CHART_FILE_NAME}" in late[rbr.SOURCES_NAME]


def test_report_this_drive_shows_the_chart_and_redraws_it_for_the_theme(
    qapp: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from conftest import stop_window_threads
    from PySide6.QtGui import QColor, QGuiApplication, QPalette
    from test_ui_main_window import _make_window

    from platterpus import paths
    from platterpus.colour_tokens import picture_colour
    from platterpus.ui.drive_report_dialog import DriveReportDialog

    monkeypatch.setattr(paths, "LOG_DIR", tmp_path)
    append_history(tmp_path / HISTORY_FILE_NAME, _history())
    window = _make_window(qapp)
    original = QPalette(qapp.palette())
    try:
        window._on_report_this_drive()
        dialog = window._single_windows["drive report"]
        assert isinstance(dialog, DriveReportDialog) and not dialog.isModal()
        copied = QGuiApplication.clipboard().text()
        assert dialog.text() == copied
        assert "Changed 14.0x to 40.0x" in copied and "across a restart" in copied

        def corner() -> str:
            image = dialog.chart_image()
            assert not image.isNull()
            return image.pixelColor(14, 14).name()

        assert corner() == picture_colour("surface", "light")
        dark = QPalette(original)
        dark.setColor(QPalette.ColorRole.Window, QColor("#202326"))
        dark.setColor(QPalette.ColorRole.WindowText, QColor("#fcfcfc"))
        qapp.setPalette(dark)
        qapp.processEvents()
        assert corner() == picture_colour("surface", "dark")
        # Asked again, the one window shows what is true now.
        append_history(
            tmp_path / HISTORY_FILE_NAME,
            [_probe("2026-11-26T08:00:00+00:00", 40.0, run="r3")],
        )
        window._on_report_this_drive()
        assert window._single_windows["drive report"] is dialog
        assert "2026-11-26 08:00 UTC" in dialog.text()
        dialog.close()
    finally:
        qapp.setPalette(original)
        qapp.processEvents()
        stop_window_threads(window)
        window.deleteLater()
