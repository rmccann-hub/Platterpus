"""The Run tests screen (TASKS R188): what it lists, says and enables.

The session it starts is `tests/test_ui_acceptance_session.py`'s subject; this
file holds the screen to the owner's design: three tabs, the box under the
choice naming blocks by TITLE (the first build showed internal names, which the
owner's screenshots caught), the evidence sentence with its mark, Run enabled
only for a test that can run, and the C2 probe pointed to in one line.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QLabel

from platterpus.config import Config
from platterpus.ui.dialogs.run_tests_dialog import (
    C2_NOTE,
    COMMIT_HEIGHT_PX,
    INTRO,
    TAB_COMBINATION,
    TAB_FILE,
    RunTestsDialog,
)
from platterpus.uiscript import blocks, prebuilt
from platterpus.uiscript.chosen_test import ChosenTest


def _screen(
    scripts: Path, started: list[ChosenTest] | None = None, *, accept: bool = True
) -> RunTestsDialog:
    def start(choice: ChosenTest) -> bool:
        if started is not None:
            started.append(choice)
        return accept

    return RunTestsDialog(
        None, config=Config(), start=start, edit=lambda _c: None, scripts_dir=scripts
    )


def _labels(screen: RunTestsDialog) -> list[str]:
    return [label.text() for label in screen.findChildren(QLabel)]


def test_the_screen_opens_on_full_and_says_it_is_evidence(
    qapp: QApplication, tmp_path: Path
) -> None:
    screen = _screen(tmp_path)
    assert INTRO in _labels(screen)
    assert screen.current_choice().name == "full"
    text = screen.summary_text()
    assert text.startswith(
        "Runs, in order: Full acceptance run: header and settings baseline, Identity"
    )
    assert prebuilt.EVIDENCE_YES in text
    assert screen._run_button.isEnabled()
    assert screen._run_button.minimumHeight() >= COMMIT_HEIGHT_PX


def test_every_name_in_the_box_is_a_title_never_an_internal_name(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The defect the owner's screenshots showed: `needripper, drivesetup`."""
    screen = _screen(tmp_path)
    screen._tabs.setCurrentIndex(TAB_COMBINATION)
    for name in ("drivesetup", "wholedisc", "pregaps"):
        screen._block_checks[name].setChecked(True)
    line = screen.summary_text().splitlines()[0]
    assert line == (
        "Runs, in order: Setup: the ripper answers, Setup: the drive's read offset, "
        "Setup: the disc identified, Drive setup check, Whole-disc rip and its "
        "checks, Pregap agreement."
    )
    words = set(line.replace(",", " ").replace(".", " ").split())
    # The run-together names (needripper, drivesetup, wholedisc…), which no title
    # contains; a name that is also an English word ("disc") may be in a title.
    english = {"disc", "identity", "overwrite", "permutations", "pregaps", "defaults"}
    names = set(blocks.BY_NAME) - english
    assert not words & names, words & names
    assert prebuilt.EVIDENCE_NO in screen.summary_text()


def test_the_combination_tab_names_what_each_block_needs_and_the_c2_probe(
    qapp: QApplication, tmp_path: Path
) -> None:
    screen = _screen(tmp_path)
    # 22: round 44's three blocks (U, V, U2) are back on the tab (TASKS R256).
    assert len(screen._block_checks) == len(blocks.combinable_blocks()) >= 22
    whole = screen._block_checks["wholedisc"].text()
    assert whole == "Whole-disc rip and its checks (needs ripper, offset, disc)"
    assert C2_NOTE in _labels(screen)
    assert "docs/rig-scripts/drivetest.sh" in C2_NOTE
    assert "developer's tool" in C2_NOTE
    screen._tabs.setCurrentIndex(TAB_COMBINATION)
    assert not screen._run_button.isEnabled(), "nothing ticked, yet Run is on"
    assert "Tick at least one test." in screen.summary_text()


def test_the_owner_s_scripts_follow_the_prebuilt_ones_marked_as_theirs(
    qapp: QApplication, tmp_path: Path
) -> None:
    (tmp_path / "mine.txt").write_text("log mine\n", encoding="utf-8")
    (tmp_path / "broken.txt").write_text("not-a-verb\n", encoding="utf-8")
    screen = _screen(tmp_path)
    items = [
        screen._prebuilt_list.item(i).text()
        for i in range(screen._prebuilt_list.count())
    ]
    assert items[: len(prebuilt.PREBUILT)] == [
        f"{t.title} — {t.duration}" for t in prebuilt.PREBUILT
    ]
    assert items[len(prebuilt.PREBUILT) :] == ["broken.txt (yours)", "mine.txt (yours)"]
    assert not any(name in " ".join(items) for name in prebuilt.LEFT_OFF_THE_LIST)
    assert screen.select_prebuilt(str(tmp_path / "mine.txt"))
    assert screen._run_button.isEnabled()
    assert "mine.txt (yours)" in screen.summary_text()
    assert screen.select_prebuilt(str(tmp_path / "broken.txt"))
    assert not screen._run_button.isEnabled()
    assert "line 1" in screen.summary_text()


def test_a_script_file_is_checked_before_run_is_enabled(
    qapp: QApplication, tmp_path: Path
) -> None:
    screen = _screen(tmp_path)
    screen._tabs.setCurrentIndex(TAB_FILE)
    assert not screen._run_button.isEnabled()
    bad = tmp_path / "binary.bin"
    bad.write_bytes(b"\xff\xfe\x00")
    screen.choose_file(bad)
    assert not screen._run_button.isEnabled()
    assert screen._file_status.text().startswith("⚠")
    good = tmp_path / "check.anyname"
    good.write_text("log ok\nrun-block repeatrip ×2 as r\n", encoding="utf-8")
    screen.choose_file(good)
    assert screen._run_button.isEnabled()
    assert screen._file_status.text().startswith("✓")
    assert prebuilt.EVIDENCE_NO in screen.summary_text()


def test_run_hands_the_choice_to_the_session_and_closes_only_if_it_started(
    qapp: QApplication, tmp_path: Path
) -> None:
    started: list[ChosenTest] = []
    refused = _screen(tmp_path, started, accept=False)
    assert refused.select_prebuilt("quickcheck")
    assert refused._on_run() is False
    assert [c.name for c in started] == ["quickcheck"]
    started.clear()
    screen = _screen(tmp_path, started)
    assert screen.select_prebuilt("drivesetup")
    assert screen._on_run() is True
    [choice] = started
    assert choice.path is None and "drive setup" in choice.text
    assert choice.blocks == ("needripper", "needdisc", "drivesetup")


def test_the_list_gives_each_tests_length_at_this_drives_speed(
    qapp: QApplication, tmp_path: Path
) -> None:
    """TASKS R263: the length beside each test is worked out by the run estimate
    at the drive's own speed, so a faster drive's list says a shorter time."""
    from platterpus.read_rate import ReadRate

    fast = ReadRate(3600.0, 1200.0, 4)  # reads at 3.0x
    screen = RunTestsDialog(
        None,
        config=Config(),
        start=lambda _c: True,
        edit=lambda _c: None,
        read_rate=fast,
        scripts_dir=tmp_path,
    )
    first = screen._prebuilt_list.item(0).text()
    full = prebuilt.PREBUILT_BY_NAME["full"]
    assert first == f"{full.title} — {full.duration_at(fast)}", first
    assert full.duration_at(fast) != full.duration, "the drive's speed was ignored"
    assert "test rig's speed" not in first


def test_the_combination_tab_offers_the_drive_tests_and_the_over_read_probe(
    qapp: QApplication, tmp_path: Path
) -> None:
    """TASKS R263: the over-read probe and the drive tests can be ticked singly
    beside Disc ISRC (R260 had room for Disc ISRC only), each with its setup."""
    screen = _screen(tmp_path)
    for name in (
        "isrctests",
        "overreadtests",
        "drivemodetests",
        "drivespeedtests",
        "drivecaptests",
    ):
        assert name in screen._block_checks, name
    screen._block_checks["overreadtests"].setChecked(True)
    names = blocks.combination(["overreadtests"])
    assert names[-1] == "overreadtests" and len(names) > 1, names


def test_no_text_on_the_screen_gives_a_source_checkout_path(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Gap G31 (TASKS R303): the C2 line sent an AppImage user to
    ``docs/rig-scripts/drivetest.sh``, a path only a source checkout has. Any
    mention of the rig scripts on this screen is the file's GitHub address."""
    from PySide6.QtWidgets import QAbstractButton

    from platterpus.help_content import REPO_URL

    screen = _screen(tmp_path)
    texts = _labels(screen) + [
        widget.text() for widget in screen.findChildren(QAbstractButton)
    ]
    mentions = [text for text in texts if "docs/rig-scripts/" in text]
    assert mentions, "the C2 line is gone; this check would pass on nothing"
    prefix = f"{REPO_URL}/blob/main/docs/rig-scripts/"
    for text in mentions:
        # Every occurrence must be inside the GitHub address, never bare.
        assert text.count("docs/rig-scripts/") == text.count(prefix), text


def test_a_row_says_the_same_figure_as_the_line_under_the_list(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TASKS R413, the owner's screen of 2026-12-22: the Full acceptance run's row
    said *about 8–13 h* and the line under it *11h 20m to 17h*. Both now walk the
    script on the same inputs: the drive's speed, its own section times, the disc
    and the settings. The history here makes one section take four times the
    model, more than the stand-in it replaces, so a row that ignored it would say
    a shorter time."""
    import json
    from types import SimpleNamespace

    from platterpus.read_rate import ReadRate
    from platterpus.uiscript import estimate_verbs, run_lengths, section_history
    from platterpus.uiscript.run_block import expand_run_blocks
    from platterpus.uiscript.script import parse

    rate = ReadRate(3600.0, 1330.0, 285)
    full = prebuilt.PREBUILT_BY_NAME["full"]
    text, problem = full.text()
    assert not problem
    steps = expand_run_blocks(parse(text)).steps
    keys = [k for k in section_history.section_keys(steps) if k.code == "F"]
    assert keys, "the Full acceptance run has no section F to learn a time for"
    row = {
        "sections": [
            {"code": keys[0].code, "title": keys[0].title, "ratio": 4.0},
        ]
    }
    learned = tmp_path / section_history.HISTORY_FILE_NAME
    learned.write_text(json.dumps(row) + "\n", encoding="utf-8")
    monkeypatch.setattr(section_history, "history_path", lambda: learned)
    window = SimpleNamespace(
        _config=Config(), _track_table=None, _read_rate_for_current_drive=lambda: rate
    )
    machine = run_lengths.ThisMachine.of(
        section_history.read_lines(learned), {}, "", window._config
    )
    under, _ = estimate_verbs.run_estimate_for_window(
        window,
        steps,
        run_size=full.size,
        tick_s=run_lengths.TICK_S,
        wait_cap_s=run_lengths.MAX_WAIT_S,
    )
    row_estimate = run_lengths.estimate_text(text, full.size, rate, machine)
    assert row_estimate.low_s == under.low_s
    without = run_lengths.estimate_text(text, full.size, rate)
    assert row_estimate.low_s > without.low_s, "the learned time was not used"
    screen = RunTestsDialog(
        None,
        config=Config(),
        start=lambda _c: True,
        edit=lambda _c: None,
        read_rate=rate,
        machine=machine,
        scripts_dir=tmp_path,
    )
    words = run_lengths.duration_words(under, uncounted=full.uncounted)
    assert screen._prebuilt_list.item(0).text() == f"{full.title} — {words}"


@pytest.mark.parametrize("state", ["another model", "the rig's model", "its own speed"])
def test_a_row_and_the_line_under_it_use_one_speed_and_say_whose(
    qapp: QApplication, tmp_path: Path, state: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TASKS R194: the list and the line under it are one figure from one speed,
    in each of the three states a drive can be in. Until 2026-12-24 a drive of
    another model had a length in the list over a line with *no total yet*, and
    one of the rig's model had the rig's speed in the line, named, over a row
    that did not say it was the rig's."""
    from types import SimpleNamespace

    from platterpus import read_rate
    from platterpus.uiscript import run_lengths, section_history
    from platterpus.uiscript.estimate_verbs import (
        estimate_for_window,
        run_estimate_for_window,
    )
    from platterpus.uiscript.run_block import expand_run_blocks
    from platterpus.uiscript.script import parse

    monkeypatch.setattr(section_history, "history_path", lambda: tmp_path / "none")
    rate = {
        "another model": None,
        "the rig's model": read_rate.seed_for(read_rate.RIG_MODEL),
        "its own speed": read_rate.fold(None, 3600.0, 1330.0),
    }[state]
    own = state == "its own speed"
    full = prebuilt.PREBUILT_BY_NAME["full"]
    text, problem = full.text()
    assert not problem
    window = SimpleNamespace(
        _config=Config(), _track_table=None, _read_rate_for_current_drive=lambda: rate
    )
    screen = RunTestsDialog(
        None,
        config=Config(),
        start=lambda _c: True,
        edit=lambda _c: None,
        read_rate=rate,
        machine=run_lengths.ThisMachine.of([], {}, "", Config()),
        scripts_dir=tmp_path,
    )
    row = screen._prebuilt_list.item(0).text()
    steps = expand_run_blocks(parse(text)).steps
    kwargs = {
        "run_size": full.size,
        "tick_s": run_lengths.TICK_S,
        "wait_cap_s": run_lengths.MAX_WAIT_S,
    }
    under, _ = run_estimate_for_window(window, steps, **kwargs)
    assert row == (
        f"{full.title} — {run_lengths.duration_words(under, uncounted=full.uncounted)}"
    )
    line = estimate_for_window(window, steps, **kwargs)
    assert "no total yet" not in line, line
    assert ("test rig's speed" in row) is not own, row
    assert ("this drive's own speed" in line) is own, line
    assert ("test rig" in line) is not own, line
