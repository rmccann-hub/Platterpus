# SPDX-License-Identifier: GPL-3.0-only
"""A date or a time in a window is in the person's own form; a record's never is.

TASKS R514, the owner, 2026-12-28: *"yes, do the shared look in 0.7.145"*. The look
asks for *Fri Jan 8, 2027* and *2:05 PM* from a program in American English, and for
the reader's own form from one that others read too. ``ui/local_time.py`` writes
both. These tests hold four things: what each kind of system gets, that a moment that
cannot be read never stops a window, that every window that showed a record's form now
shows the person's, and that no record ever does.
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
import time
import unicodedata
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from conftest import repo_files
from hypothesis import given
from hypothesis import strategies as st
from PySide6.QtCore import QLocale, Qt
from PySide6.QtWidgets import QApplication, QLabel, QStatusBar

from platterpus import build_info, drive_review, install_health
from platterpus.session_marker import Note
from platterpus.ui import local_time
from platterpus.ui.help_dialogs import AboutDialog
from platterpus.ui.main_window_deps import _new_dependency_status_label
from platterpus.ui.main_window_unfinished_tests import packed_text
from platterpus.ui.rip_progress import RipProgress
from platterpus.unfinished_tests import Unfinished

_ROOT: Path = Path(__file__).resolve().parents[1]
_SRC: Path = _ROOT / "src" / "platterpus"

#: A Friday afternoon whose day, month, hour and minute are all different numbers, so
#: that two of them changing places shows. No zone: it is taken as it stands.
_MOMENT: datetime = datetime(2027, 1, 8, 14, 5, 9)  # noqa: DTZ001 — a wall clock

_US: QLocale = QLocale("en_US")
_GERMAN: QLocale = QLocale("de_DE")


@pytest.fixture()
def american(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(local_time, "_system", lambda: _US)


@pytest.fixture()
def german(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(local_time, "_system", lambda: _GERMAN)


@pytest.fixture()
def new_york(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


# --- What each kind of system gets ------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "day", "clock", "with_seconds"),
    [
        # The look's own examples, and the only date with letters in it.
        ("en_US", "Fri Jan 8, 2027", "2:05 PM", "2:05:09 PM"),
        ("de_DE", "08.01.27", "14:05", "14:05:09"),
        ("en_GB", "08/01/2027", "14:05", "14:05:09"),
        # A full stop between the numbers, which a colon written by hand would lose.
        ("da_DK", "08.01.2027", "14.05", "14.05.09"),
        ("ja_JP", "2027/01/08", "14:05", "14時05分09秒"),
        # Hebrew is written from right to left; its numbers are ours, so no mark.
        ("he_IL", "8.1.2027", "14:05", "14:05:09"),
        # A system that names no country: the look's date, and a 24-hour clock.
        ("C", "Fri Jan 8, 2027", "14:05", "14:05:09"),
    ],
)
def test_each_system_gets_its_own_form(
    name: str, day: str, clock: str, with_seconds: str
) -> None:
    form = QLocale(name)
    assert local_time.day(_MOMENT, form) == day
    assert local_time.clock(_MOMENT, locale=form) == clock
    assert local_time.clock(_MOMENT, seconds=True, locale=form) == with_seconds
    assert local_time.day_and_clock(_MOMENT, form) == f"{day}, {clock}"


def _begins_at_the_left(label: QLabel) -> bool:
    """Whether the line on the screen starts at the label's left edge, from its pixels.

    From the pixels and not from a text layout made here: Qt lays out a label whose text
    can be selected with other code than a plain one, and a check of one of the two
    passed while the rip's status line was turned round (2026-12-28).
    """
    # Shown in the window it belongs to, whose layout gives it the whole width.
    label.window().resize(900, 260)
    label.window().show()
    QApplication.processEvents()
    image = label.grab().toImage()
    label.window().hide()
    assert image.width() > 800, "the label did not get the window's width"
    empty = image.pixel(image.width() // 2, 0)
    inked = [
        x
        for x in range(image.width())
        if any(image.pixel(x, y) != empty for y in range(image.height()))
    ]
    assert inked, "nothing was drawn"
    # One short line in a wide label: it touches one edge and stays far from the other.
    assert max(inked) - min(inked) < image.width() // 2
    return min(inked) < image.width() // 4


def test_an_arabic_time_does_not_turn_the_sentence_round(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Qt takes a line's direction from its first letter that has one. The time in
    front of the rip's status is in Arabic letters there, and it turned the English
    sentence behind it round."""
    monkeypatch.setattr(local_time, "_system", lambda: QLocale("ar_EG"))
    widget = RipProgress()
    widget._now = lambda: _MOMENT
    widget.set_status("Ripping track 5 of 14…")
    status = widget._status_label
    # The two real labels that begin with a time: this one's text can be selected and
    # the tool check's cannot, so between them they go through both of Qt's ways.
    bar = QStatusBar()
    tools = _new_dependency_status_label(bar)
    tools.setText(status.text())
    selectable = Qt.TextInteractionFlag.TextSelectableByMouse
    assert status.textInteractionFlags() & selectable
    assert not tools.textInteractionFlags() & selectable
    for label in (status, tools):
        assert _begins_at_the_left(label)
        # And the marks are what does it: without them, the line turns round.
        label.setText(re.sub("[\u200e\u2068\u2069]", "", label.text()))
        assert not _begins_at_the_left(label)
    # The pair around the time matters where a number follows it: "14 of 20" would
    # be taken into the Arabic run. Last, so that the screen above is asked first.
    time_shown = local_time.clock(_MOMENT, seconds=True)
    assert time_shown == "\u200e\u2068٢:٠٥:٠٩ م\u2069"


def test_every_system_qt_knows_gives_back_the_same_moment() -> None:
    """The time zone Qt adds to a time with seconds is cut out of each system's own
    pattern, and a pattern it did not fit would lose a number or keep a zone's."""

    def numbers(text: str) -> list[int]:
        return [
            int("".join(str(unicodedata.digit(d)) for d in run))
            for run in re.findall(r"\d{1,9}", text)
        ]

    every = QLocale.matchingLocales(
        QLocale.Language.AnyLanguage,
        QLocale.Script.AnyScript,
        QLocale.Country.AnyCountry,
    )
    assert len(every) > 500, "Qt's list of systems was not read"
    wrong: list[str] = []
    for form in every:
        full = local_time.clock(_MOMENT, seconds=True, locale=form)
        if numbers(full) not in ([14, 5, 9], [2, 5, 9]):
            wrong.append(f"{form.name()}: {full}")
        # Outside its quoted words, a pattern's only use for a t is the time zone.
        pattern = re.sub(r"'[^']{0,40}'", "", local_time._with_seconds(form))
        if "t" in pattern:
            wrong.append(f"{form.name()}: the zone is still in {pattern}")
        if numbers(local_time.clock(_MOMENT, locale=form)) not in ([14, 5], [2, 5]):
            wrong.append(f"{form.name()}: {local_time.clock(_MOMENT, locale=form)}")
        of_day = set(numbers(local_time.day(_MOMENT, form)))
        if 8 not in of_day or not of_day & {27, 2027}:
            wrong.append(f"{form.name()}: {local_time.day(_MOMENT, form)}")
    assert not wrong, wrong


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        ({"LANG": "en_US.UTF-8"}, "Fri Jan 8, 2027|2:05:09 PM"),
        # The date and time setting counts, not the language.
        ({"LANG": "en_US.UTF-8", "LC_TIME": "de_DE.UTF-8"}, "08.01.27|14:05:09"),
        ({"LANG": "de_DE.UTF-8", "LC_TIME": "en_US.UTF-8"}, "Fri Jan 8, 2027|"),
        # No setting at all, and one that names nothing.
        ({}, "Fri Jan 8, 2027|14:05:09"),
        ({"LC_ALL": "xx_NOWHERE.UTF-8"}, "Fri Jan 8, 2027|14:05:09"),
    ],
)
def test_the_systems_own_settings_are_read(
    settings: dict[str, str], expected: str
) -> None:
    """In a process of its own, because Qt reads the settings once."""
    bare = {
        k: v
        for k, v in os.environ.items()
        if k not in ("LANG", "LANGUAGE") and not k.startswith("LC_")
    }
    code = (
        "from datetime import datetime\n"
        "from platterpus.ui import local_time as t\n"
        "m = datetime(2027, 1, 8, 14, 5, 9)\n"
        "print(t.day(m) + '|' + t.clock(m, seconds=True))\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        env={**bare, **settings, "PYTHONPATH": str(_SRC.parent), "PYTHONUTF8": "1"},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip().startswith(expected)


# --- Which moment it is -----------------------------------------------------------------


def test_a_records_utc_moment_is_shown_on_the_persons_own_clock(new_york: None) -> None:
    """2 in the morning in London is the evening before in New York."""
    late = "2027-01-09T02:05:09+00:00"
    assert local_time.day_and_clock(late, _US) == "Fri Jan 8, 2027, 9:05 PM"
    seconds = datetime.fromisoformat(late).timestamp()
    assert local_time.day_and_clock(seconds, _US) == "Fri Jan 8, 2027, 9:05 PM"
    # Our records are in UTC, so one that does not say is read as that.
    assert local_time.day(late.removesuffix("+00:00"), _US) == "Fri Jan 8, 2027"
    # But a record that holds only a date means that date, wherever it is read.
    assert local_time.day("2027-01-09", _US) == "Sat Jan 9, 2027"


@pytest.mark.parametrize(
    "moment",
    [
        1e18,  # seconds: far past the year 9999, where a date ends
        -1e18,
        1e999,  # Python reads this as infinity
        "",
        "yesterday",
        "0001-01-01T00:00:00+14:00",  # the year 0 in UTC, which a date cannot hold
        None,
    ],
)
def test_a_moment_that_cannot_be_read_is_empty(moment: object) -> None:
    for shown in (
        local_time.day(moment, _US),  # type: ignore[arg-type]  # the point of the test
        local_time.clock(moment, locale=_US),  # type: ignore[arg-type]  # as above
        local_time.day_and_clock(moment, _US),  # type: ignore[arg-type]  # as above
    ):
        assert shown == ""


def test_a_number_that_is_no_number_is_empty_too() -> None:
    assert local_time.day(float("nan"), _US) == ""
    assert local_time.day(10**400, _US) == ""  # more than a float can hold


@given(
    moment=st.one_of(
        st.floats(),
        st.integers(),
        st.text(max_size=40),
        st.datetimes(),
        st.datetimes(timezones=st.sampled_from([UTC, timezone(timedelta(hours=-14))])),
        st.datetimes().map(datetime.isoformat),
    ),
    name=st.sampled_from(["C", "en_US", "de_DE", "ar_EG", "he_IL", "ko_KR", "bg_BG"]),
)
def test_it_never_raises(moment: datetime | float | str, name: str) -> None:
    form = QLocale(name)
    date = local_time.day(moment, form)
    assert bool(date) == bool(local_time.clock(moment, seconds=True, locale=form))
    assert bool(date) == bool(local_time.day_and_clock(moment, form))


# --- The windows show the person's form -------------------------------------------------


def test_the_rips_status_line_keeps_its_seconds(
    qapp: QApplication, american: None
) -> None:
    widget = RipProgress()
    widget._now = lambda: _MOMENT
    widget.set_status("Ripping track 5 of 14…")
    assert widget._status_label.text() == "2:05:09 PM · Ripping track 5 of 14…"
    # What a script and the desktop notification read holds no time, as before.
    assert widget.current_status() == "Ripping track 5 of 14…"


def test_the_note_on_cut_short_tests_parts_american_dates(american: None) -> None:
    first = Unfinished(Path("/t/a"), Note(started=_MOMENT.timestamp()))
    next_day = _MOMENT + timedelta(days=1)
    second = Unfinished(Path("/t/b"), Note(started=next_day.timestamp()))
    assert packed_text((first,)).startswith("ⓘ The test of Fri Jan 8, 2027 stopped")
    # An American date holds a comma, so commas between two of them would run together.
    assert "2 tests (Fri Jan 8, 2027; Sat Jan 9, 2027)" in packed_text((first, second))


def test_a_cut_short_test_with_no_date_is_not_called_1970(american: None) -> None:
    said = packed_text((Unfinished(Path("/t/a"), Note()),))
    assert said.startswith("ⓘ The test of an unknown date stopped")


def test_about_shows_the_persons_clock_and_the_record_shows_utc(
    german: None, new_york: None
) -> None:
    at = "2027-01-08T19:05:09+00:00"
    now = datetime(2027, 1, 8, 19, 9, 9, tzinfo=UTC)
    record = build_info.describe_measured_at(at, now)
    assert record == "measured 4 minutes ago (19:05 UTC)"
    shown = build_info.describe_measured_at(at, now, clock=local_time.clock)
    assert shown == "measured 4 minutes ago (14:05)"
    inventory = build_info.component_inventory(None)
    inventory["dependencies"] = {}
    inventory["dependencies_measured_at"] = at
    page = AboutDialog._build_markdown(inventory)
    assert "### Dependencies (measured" in page
    assert "(14:05)" in page and "UTC" not in page.split("### Dependencies")[1]


def test_the_age_of_a_measurement_is_worded_as_before() -> None:
    now = datetime(2026, 9, 24, 17, 0, tzinfo=UTC)

    def said(ago: timedelta) -> str:
        shown = build_info.describe_measured_at((now - ago).isoformat(), now)
        return shown.partition(" (")[0]

    assert said(timedelta(seconds=59)) == "measured just now"
    assert said(timedelta(seconds=60)) == "measured 1 minute ago"
    assert said(timedelta(minutes=59)) == "measured 59 minutes ago"
    assert said(timedelta(minutes=60)) == "measured 1 hour ago"
    assert said(timedelta(hours=26)) == "measured 26 hours ago"


#: A drive that was set up, and reviewed late on the evening of Dec 5 in New York.
_DRIVE_FACTS = install_health.DriveSetupFacts(
    label="PIONEER BDR",
    firmware_now="1.51",
    cache_state="measured",
    cache_measured_under="1.51",
    offset_saved=True,
    offset_saved_at="2026-11-20T15:04:05+00:00",
    last_review_at="2026-12-06T02:30:00+00:00",
)


def test_abouts_drive_line_has_the_persons_dates(
    american: None, new_york: None
) -> None:
    shown = install_health.drive_setup_line(_DRIVE_FACTS, local_time.day)
    assert "firmware 1.51 on Fri Nov 20, 2026. This is the" in shown
    assert shown.endswith("Its last drive review ran on Sat Dec 5, 2026.")
    # A date that cannot be read is left out rather than shown half.
    odd = replace(_DRIVE_FACTS, offset_saved_at="sometime", last_review_at="")
    shown = install_health.drive_setup_line(odd, local_time.day)
    assert "firmware 1.51. This is the" in shown and "review" not in shown


# --- No record does ---------------------------------------------------------------------

#: The windows that write a date or a time for a person, and which one. A new one is
#: added here on purpose, after asking who reads it (`docs/architecture.md` → *Show a
#: date or a time*).
_WINDOWS: dict[str, str] = {
    "ui/clean_up_dialog.py": "when each old file last changed",
    "ui/help_dialogs.py": "About: when the tools were last checked",
    "ui/main_window_deps.py": "the clock in front of the tool check's sentence",
    "ui/main_window_drive_review.py": "Set up drive: when the review ran",
    "ui/main_window_provision.py": "About: when the drive was set up",
    "ui/main_window_unfinished_tests.py": "the day of a test that was cut short",
    "ui/rip_progress.py": "the clock in front of the rip's status",
}

#: The places in ``ui/`` that write a RECORD's time, and how many each has: the rip
#: report's times, a drive profile's, and the list of windows that came forward.
_RECORD_TIMES: dict[str, int] = {
    "ui/dialogs/front_events.py": 1,
    "ui/main_window_drive.py": 1,
    "ui/main_window_rip.py": 5,
}


def _trees(within: str) -> dict[str, ast.Module]:
    """Our own code under ``within`` (``""`` for all of it), by its name in the package,
    or in the repository for a script."""
    found: dict[str, ast.Module] = {}
    for base in (_SRC, _ROOT / "scripts"):
        for path in repo_files(base):
            name = path.relative_to(_SRC if base == _SRC else _ROOT).as_posix()
            if name.endswith(".py") and name.startswith(within):
                found[name] = ast.parse(path.read_text(encoding="utf-8"))
    return found


def _imports_the_helper(tree: ast.Module) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            names = {alias.name for alias in node.names}
            if module.endswith("local_time") or "local_time" in names:
                return True
        elif isinstance(node, ast.Import):
            if any(alias.name.endswith("local_time") for alias in node.names):
                return True
    return False


def _written_times(tree: ast.Module) -> int:
    """How often the code writes a date or a time itself: ``strftime``, ``isoformat``,
    ``ctime``, or a ``%`` form inside an f-string."""
    found = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            found += node.func.attr in ("strftime", "isoformat", "ctime", "asctime")
        elif isinstance(node, ast.FormattedValue) and node.format_spec is not None:
            found += bool(re.search(r"%[a-zA-Z]", ast.unparse(node.format_spec)))
    return found


def test_only_these_windows_use_the_persons_form() -> None:
    """A log, a report, a JSON file or a file's name written in one person's own form
    could not be sorted, compared, or read by the fork."""
    ours = _trees("")
    # Without the scripts, or with half of the package, the sweep would say less.
    assert "scripts/check.py" in ours and "eac_log_export.py" in ours
    users = {name for name, tree in ours.items() if _imports_the_helper(tree)}
    assert users == set(_WINDOWS)


def test_no_window_writes_a_date_on_its_own() -> None:
    found = {
        name: count
        for name, tree in _trees("ui/").items()
        if name != "ui/local_time.py" and (count := _written_times(tree))
    }
    assert found == _RECORD_TIMES


def test_the_sweep_sees_each_way_of_writing_a_time() -> None:
    """Both sweeps above pass over nothing at all if they cannot see one."""
    for code in (
        "now.strftime('%H:%M')",
        "now.isoformat()",
        "f'{now:%H:%M:%S} · {text}'",
        "f'{now.astimezone():%d} of'",
    ):
        assert _written_times(ast.parse(code)) == 1, code
    assert _written_times(ast.parse("f'{share:.0%} of {name:>4}'")) == 0
    for code in (
        "from platterpus.ui import local_time",
        "from platterpus.ui.local_time import day",
        "import platterpus.ui.local_time as when",
    ):
        assert _imports_the_helper(ast.parse(code)), code


def test_the_records_these_windows_share_never_ask_for_the_persons_form(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Three sentences go to a window AND to a record. The record's half is written
    without the helper, whatever system it is written on."""

    def refuse() -> QLocale:
        raise AssertionError("a record asked for the person's own form")

    monkeypatch.setattr(local_time, "_system", refuse)
    at = "2026-12-05T18:00:00+00:00"
    review = drive_review.DriveReview(reviewed_at=at)
    assert review.lines()[0] == "Drive review of 2026-12-05 18:00 UTC."
    now = datetime(2026, 12, 5, 18, 0, 30, tzinfo=UTC)
    said = build_info.describe_measured_at(at, now)
    assert said == "measured just now (18:00 UTC)"
    (finding,) = install_health.check_drive_setup_current(_DRIVE_FACTS)
    assert "the last drive review ran 2026-12-06 02:30 UTC" in finding.text
