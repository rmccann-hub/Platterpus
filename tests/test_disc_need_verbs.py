"""TASKS R388: the disc-need verbs, against a stand-in window (no drive here).

``start-disc``, ``next-disc`` (the disc loop's ask, any order), ``classify-disc``
(one disc fills every need it meets), ``if-disc`` (a section runs only on the
disc it is for, and a rig section only on the rig's own disc), ``disc-needs``
(what was filled, what was declined), the console's damaged-disc offer, and the
graders of the CD-R and set parts. The stand-in window and the person are
`tests/test_disc_swap.py`'s, so the swap here is the one `swap-disc` uses.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QDialog
from test_disc_swap import (
    _Clock,
    _run_steps,
    _runner,
    _swap_window,
    _wait_for_threads,
)
from test_flac_metadata import build_flac

from platterpus import drive_media, drive_tray
from platterpus.adapters.musicbrainz_client import ReleaseDetail, ReleaseSummary
from platterpus.uiscript import disc_part_verbs, disc_roles, disc_swap_verbs
from platterpus.uiscript.disc_ledger import DECLINED, FILLED, OPEN
from platterpus.uiscript.disc_part_verbs import SetRip
from platterpus.uiscript.disc_roles import (
    NEED_CDR,
    NEED_DAMAGED,
    NEED_SET,
    NEED_START,
    NEED_UNKNOWN,
)
from platterpus.uiscript.report import Outcome, render
from platterpus.uiscript.runner import ScriptRunner, _pick_alternatives
from platterpus.uiscript.script import Step, parse

START = disc_roles.RIG_START_DISC
OWN = "ownRecordingsCdr00000000000-"
SET_ONE = "setDiscOne00000000000000000-"
SET_TWO = "setDiscTwo00000000000000000-"
CDR_PROBE = "Recordable:     yes, CD-R (drive's current profile)\n"


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    """The swap's clock, moved by the test (as in `test_disc_swap.py`)."""
    fake = _Clock()
    monkeypatch.setattr(disc_swap_verbs, "_clock", fake)
    return fake


@pytest.fixture
def trays(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Each tray opening, by the thread that asked: never the GUI thread."""
    import threading

    opened: list[str] = []

    def open_tray(_device: str) -> tuple[bool, str]:
        opened.append(threading.current_thread().name)
        return True, ""

    monkeypatch.setattr(drive_tray, "open_tray", open_tray)
    return opened


def _hold_release(
    win: Any, mbid: str, title: str, number: int = 1, total: int = 1
) -> None:
    """The window holds a release, as `_on_release_detail` leaves it."""
    summary = ReleaseSummary(
        mbid=mbid,
        title=title,
        artist_credit="Artist",
        disc_number=number,
        total_discs=total,
    )
    win._current_release_id = mbid
    win._current_release_detail = ReleaseDetail(summary=summary, tracks=())


def _in_a_block(text: str, label: str, line: int = 40) -> list[Step]:
    """``text`` as `run-block` expands one run: every step shares one line."""
    return [
        dataclasses.replace(s, line_no=line, source=f"[{label}] {s.source}")
        for s in parse(text.replace("(label)", label))
    ]


# --- pick-release: `or` and `started` -----------------------------------------


def test_pick_release_tries_each_alternative_and_started_is_the_start_disc() -> None:
    assert _pick_alternatives(["d14a7546", "or", "1", "600"], "") == (
        ("d14a7546", "1"),
        ["600"],
        "",
    )
    assert _pick_alternatives(["started", "600"], "abc-mbid") == (
        ("abc-mbid",),
        ["600"],
        "",
    )
    assert _pick_alternatives(["2"], "")[:2] == (("2",), [])
    wanted, _rest, problem = _pick_alternatives(["started"], "")
    assert wanted == () and "neither a start-disc step" in problem, "never guessed"
    assert _pick_alternatives(["1", "600", "extra"], "")[2], "stray words refused"


# --- start-disc -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "says", "never"),
    [
        # The run of 2026-12-25: four releases offered, twice, and none chosen.
        ((START, 4), "MusicBrainz lists it, and no release was chosen", "no answer"),
        (("", 0), "MusicBrainz gave no answer in time", "no release was chosen"),
        # An answer about the disc before this one says nothing about this one.
        ((OWN, 4), "MusicBrainz gave no answer in time", "no release was chosen"),
        ((START, 0), "MusicBrainz gave no answer in time", "no release was chosen"),
    ],
)
def test_start_disc_says_what_musicbrainz_really_answered(
    qapp: Any, answer: tuple[str, int], says: str, never: str
) -> None:
    """TASKS R434, the fork's PP-29: the run ended on a reason that was not so."""
    win = _swap_window(START, 14)
    win._last_mb_answer = answer
    runner, _said = _runner(win)
    runner._reset_disc_needs()
    runner._execute(parse("start-disc")[0])
    row = runner._report.steps[-1]
    assert row.outcome is Outcome.FAIL, "it still cannot start on it"
    assert says in row.detail and never not in row.detail, row.detail


def test_start_disc_passes_on_a_known_disc_and_says_whether_it_is_the_rig_s(
    qapp: Any,
) -> None:
    win = _swap_window(START, 14)
    _hold_release(win, "rel-start", "An Album")
    runner, _said = _runner(win)
    runner._reset_disc_needs()
    runner._execute(parse("start-disc")[0])
    row = runner._report.steps[-1]
    assert row.outcome is Outcome.PASS, row.detail
    assert "this rig's own start disc" in row.detail
    assert runner._start_release == "rel-start"
    assert runner._report.discs["needs"][0]["state"] == FILLED  # type: ignore[index]  # the ledger's dict, read back as the report carries it

    other = _swap_window(OWN, 4)
    _hold_release(other, "rel-other", "Short")
    runner2, _ = _runner(other)
    runner2._reset_disc_needs()
    runner2._execute(parse("start-disc")[0])
    row2 = runner2._report.steps[-1]
    assert row2.outcome is Outcome.FAIL and "at least 5" in row2.detail
    assert runner2._start_release == "", "a disc that cannot start gives no release"


# --- next-disc: any disc, the needs in plain words, and how it ends ------------


class UnknownAlbumDialog(QDialog):
    """Named as the product's, which the runner finds by class name."""


def test_the_loop_asks_for_any_disc_in_plain_words_and_readies_an_unknown_one(
    qapp: Any, clock: _Clock, trays: list[str]
) -> None:
    win = _swap_window(START, 14)
    runner, said = _runner(win)
    runner._reset_disc_needs()
    offer = UnknownAlbumDialog()
    start = clock.now

    def person(now: float) -> None:
        _wait_for_threads()
        if now - start < 60:
            win._media_watcher.last_status = drive_media.OPEN
            win._current_disc_id, win._current_num_tracks = "", 0
        else:
            win._media_watcher.last_status = drive_media.DISC
            win._current_disc_id, win._current_num_tracks = OWN, 16
            if not offer.isVisible() and runner._loop_musicbrainz != "unknown":
                offer.show()

    _run_steps(runner, parse("next-disc 720"), clock, person)
    row = runner._report.steps[-1]
    assert row.outcome is Outcome.PASS, row.detail
    assert "'Rip as unknown album' was accepted" in row.detail
    assert offer.result() == QDialog.DialogCode.Accepted
    assert runner._loop_musicbrainz == disc_roles.MB_UNKNOWN
    asked = said[0]
    assert "another disc you have, in any order" in asked
    for need in (NEED_UNKNOWN, NEED_CDR, NEED_DAMAGED, NEED_SET):
        assert disc_roles.NEEDS_BY_KEY[need].request in asked
    assert "reference" not in asked.lower() and "police" not in asked.lower()
    assert trays == ["swap-disc"], "the one wait swap-disc uses opened the tray"


def test_the_tray_closed_empty_ends_the_loop_and_declines_what_is_wanted(
    qapp: Any, clock: _Clock, trays: list[str]
) -> None:
    win = _swap_window(START, 14)
    runner, _said = _runner(win)
    runner._reset_disc_needs()
    steps = _in_a_block("next-disc 30\nclassify-disc (label)\nlog after", "disc1")

    def person(_now: float) -> None:
        _wait_for_threads()
        win._media_watcher.last_status = drive_media.EMPTY
        win._current_disc_id, win._current_num_tracks = "", 0
        if len(trays) and not getattr(person, "opened", False):
            win._media_watcher.last_status = drive_media.OPEN
            person.opened = True  # type: ignore[attr-defined]  # a flag on the callback

    _run_steps(runner, steps, clock, person)
    rows = runner._report.steps
    assert rows[0].outcome is Outcome.INFO and "the discs are done" in rows[0].detail
    assert "Declined, not failed" in rows[0].detail
    assert [r.outcome for r in rows[1:]] == [Outcome.SKIPPED, Outcome.SKIPPED]
    assert all(r.declined_by_census for r in rows[1:]), "declined, never failed"
    ledger = runner._needs_ledger()
    assert all(ledger.needs[k].state == DECLINED for k in disc_roles.LOOP_NEEDS)
    assert runner._report.ok


# --- classify-disc: one disc fills every need it meets -------------------------


def test_a_cd_r_of_one_s_own_recordings_fills_unknown_and_cdr_at_once(
    qapp: Any,
) -> None:
    win = _swap_window(OWN, 16)
    runner, _ = _runner(win)
    runner._reset_disc_needs()
    runner._loop_musicbrainz = disc_roles.MB_UNKNOWN
    runner._last_cyanrip_argv = ["cyanrip", "-N", "-d", "/dev/sr0", "-I"]
    runner._last_cyanrip_output = CDR_PROBE
    runner._execute(parse("classify-disc disc1")[0])
    row = runner._report.steps[-1]
    assert row.outcome is Outcome.INFO
    assert "CD-R: the drive's profile says CD-R (measured)" in row.detail
    assert "damaged: not marked as damaged" in row.detail
    assert "used as: a disc MusicBrainz does not know; a CD-R you burned" in row.detail
    ledger = runner._needs_ledger()
    assert ledger.needs[NEED_UNKNOWN].by == ("disc1",)
    assert ledger.needs[NEED_CDR].by == ("disc1",)
    # A probe that was not an -I of this disc says nothing about it.
    win2 = _swap_window(OWN, 16)
    runner2, _ = _runner(win2)
    runner2._reset_disc_needs()
    runner2._last_cyanrip_argv = ["cyanrip", "-N", "-l", "1"]
    runner2._last_cyanrip_output = CDR_PROBE
    runner2._execute(parse("classify-disc disc1")[0])
    assert runner2._needs_ledger().needs[NEED_CDR].state == OPEN


def test_a_disc_marked_damaged_while_the_loop_asked_is_offered_not_measured(
    qapp: Any,
) -> None:
    win = _swap_window(OWN, 12)
    runner, said = _runner(win)
    runner._reset_disc_needs()
    runner.offer_damaged()
    assert not runner._offered_damaged, "no offer is taken while nothing asks"
    runner._loop_asking = True
    runner._index = 0
    runner._swap_countdown = ("another disc", 1e12, 0)
    assert runner.disc_offer_open()
    runner.offer_damaged()
    assert runner.disc_offered_damaged() and "offered by you" in said[-1]
    runner._execute(parse("classify-disc disc1")[0])
    row = runner._report.steps[-1]
    assert "damaged: you marked it as damaged in the console (offered)" in row.detail
    assert runner._needs_ledger().needs[NEED_DAMAGED].by == ("disc1",)


# --- if-disc: a part on its disc, a rig section on the rig's disc ---------------

_GATED = "\n".join(
    [
        "log --- Z19. the part for a burned disc ---",
        "if-disc fills cdr for a CD-R",
        "log inside the part",
        "log --- Z20. the next section ---",
        "log runs",
    ]
)


def test_a_part_runs_on_the_disc_given_its_need_and_is_declined_elsewhere(
    qapp: Any,
) -> None:
    win = _swap_window(OWN, 16)
    runner, _ = _runner(win)
    runner._reset_disc_needs()
    runner._loop_musicbrainz = disc_roles.MB_UNKNOWN
    runner._last_cyanrip_argv = ["-I"]
    runner._last_cyanrip_output = CDR_PROBE
    runner._execute(parse("classify-disc disc1")[0])
    for step in parse(_GATED):
        runner._execute(step)
    rows = runner._report.steps[1:]
    assert [r.outcome for r in rows] == [Outcome.PASS] * 5, [r.detail for r in rows]
    entry = runner._needs_ledger().entry("disc1")
    assert entry is not None and entry.ran == {NEED_CDR: ["Z19"]}

    pressed = _swap_window(SET_ONE, 12)
    _hold_release(pressed, "rel", "Pressed")
    runner2, _ = _runner(pressed)
    runner2._reset_disc_needs()
    runner2._loop_musicbrainz = disc_roles.MB_KNOWN
    runner2._execute(parse("classify-disc disc1")[0])
    for step in parse(_GATED):
        runner2._execute(step)
    rows = runner2._report.steps[1:]
    assert [r.outcome for r in rows] == [
        Outcome.PASS,
        Outcome.INFO,
        Outcome.SKIPPED,
        Outcome.PASS,
        Outcome.PASS,
    ], [r.detail for r in rows]
    assert rows[2].declined_by_census, "declined, not failed"
    assert "this section is for a CD-R you burned" in rows[1].detail
    assert runner2._report.ok


def test_a_classified_disc_taken_out_since_does_not_open_its_part(
    qapp: Any,
) -> None:
    """The gate checks the disc ID, not only the label: a disc changed since is
    never taken for the one that was classified."""
    win = _swap_window(OWN, 16)
    runner, _ = _runner(win)
    runner._reset_disc_needs()
    runner._loop_musicbrainz = disc_roles.MB_UNKNOWN
    runner._execute(parse("classify-disc disc1")[0])
    win._current_disc_id = SET_ONE
    runner._execute(parse("if-disc fills unknown")[0])
    assert runner._report.steps[-1].outcome is Outcome.INFO


def test_a_rig_section_runs_on_the_rig_s_disc_and_is_declined_on_another(
    qapp: Any,
) -> None:
    script = f"log --- R1. tracks 3 and 5 ---\nif-disc is {START} its tracks\nlog body"
    rig = _swap_window(START, 14)
    runner, _ = _runner(rig)
    runner._reset_disc_needs()
    for step in parse(script):
        runner._execute(step)
    assert [r.outcome for r in runner._report.steps] == [Outcome.PASS] * 3
    other = _swap_window(OWN, 14)
    runner2, _ = _runner(other)
    runner2._reset_disc_needs()
    for step in parse(script):
        runner2._execute(step)
    rows = runner2._report.steps
    assert [r.outcome for r in rows] == [Outcome.PASS, Outcome.INFO, Outcome.SKIPPED]
    assert "this rig's own start disc" in rows[1].detail
    bad = _swap_window(OWN, 14)
    runner3, _ = _runner(bad)
    runner3._execute(parse("if-disc is pNtImOkd")[0])
    assert runner3._report.steps[-1].outcome is Outcome.ERROR


# --- disc-needs: the summary, and a required need ------------------------------


def test_disc_needs_says_what_filled_what_and_fails_only_a_required_one(
    qapp: Any,
) -> None:
    win = _swap_window(START, 14)
    _hold_release(win, "rel-start", "An Album")
    runner, _ = _runner(win)
    runner._reset_disc_needs()
    runner._execute(parse("start-disc")[0])
    runner._loop_end_why = "the tray was closed with no disc in it"
    runner._execute(parse("disc-needs")[0])
    row = runner._report.steps[-1]
    assert row.outcome is Outcome.INFO, row.detail
    assert "✓ the disc you start with: filled by the disc you started with" in (
        row.detail
    )
    assert "ⓘ a CD-R you burned: declined, not failed" in row.detail
    assert "the tray was closed with no disc in it" in row.detail
    text = render(runner._report)
    assert "Discs, and what each was used for:" in text
    assert runner._report.as_dict()["discs"]

    never = _swap_window(OWN, 3)
    runner2, _ = _runner(never)
    runner2._reset_disc_needs()
    runner2._execute(parse("disc-needs")[0])
    row2 = runner2._report.steps[-1]
    assert row2.outcome is Outcome.FAIL and "the disc you start with" in row2.detail
    assert runner2._needs_ledger().needs[NEED_START].state == OPEN


# --- The CD-R and set parts' graders -------------------------------------------


def test_the_cd_r_part_wants_the_report_to_say_recordable_and_note_it() -> None:
    good = {
        "rip": {"recordable": "cdr"},
        "issues": [{"severity": "info", "code": "recordable_disc", "message": "m"}],
    }
    assert disc_part_verbs.grade_recordable(good).passed
    assert not disc_part_verbs.grade_recordable({"rip": {"recordable": "cdrom"}}).passed
    unnoted = {"rip": {"recordable": "cdrw"}, "issues": []}
    grade = disc_part_verbs.grade_recordable(unnoted)
    assert not grade.passed and "recordable_disc" in grade.detail
    assert not disc_part_verbs.grade_recordable({}).passed


def _set_rip(label: str, number: int, album: str = "Roots", tag: str = "") -> SetRip:
    return SetRip(label, label, number, 4, album, tag or str(number), "4")


def test_two_discs_of_a_set_agree_on_number_total_and_album() -> None:
    first, second = _set_rip("disc1", 1), _set_rip("disc2", 2)
    assert disc_part_verbs.grade_disc_set(first, second).passed
    wrong = disc_part_verbs.grade_disc_set(first, _set_rip("disc2", 2, tag="1"))
    assert not wrong.passed and "MusicBrainz says it is disc 2" in wrong.detail
    renamed = disc_part_verbs.grade_disc_set(first, _set_rip("disc2", 2, "Other"))
    assert not renamed.passed and "album names differ" in renamed.detail
    alone = disc_part_verbs.grade_set_disc_alone(first)
    assert alone.passed and "completes the check" in alone.detail


def test_a_set_disc_s_tags_are_read_from_its_own_flac(tmp_path: Path) -> None:
    flac = build_flac(
        tmp_path / "01.flac", ["ALBUM=Roots", "DISCNUMBER=2", "DISCTOTAL=4"]
    )
    rip = disc_part_verbs.read_set_rip("disc2", SET_TWO, 2, 4, flac)
    assert (rip.album, rip.disc_tag, rip.total_tag, rip.problem) == (
        "Roots",
        "2",
        "4",
        "",
    )
    missing = disc_part_verbs.read_set_rip("disc2", SET_TWO, 2, 4, None)
    assert missing.problem and not disc_part_verbs.grade_set_disc_alone(missing).passed


def test_expect_disc_set_grades_the_pair_on_the_second_disc(
    qapp: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The handler records each set disc's rip and grades the pair on the second."""
    win = _swap_window(SET_ONE, 16)
    runner, _ = _runner(win)
    runner._reset_disc_needs()
    runner._reset_disc_parts()
    folders = {"disc1": tmp_path / "one", "disc2": tmp_path / "two"}
    for label, number in (("disc1", 1), ("disc2", 2)):
        folders[label].mkdir()
        build_flac(
            folders[label] / "01.flac",
            ["ALBUM=Roots", f"DISCNUMBER={number}", "TOTALDISCS=4"],
        )
    report = {"tracks": [{"number": 1, "filename": "01.flac"}]}
    current: dict[str, Path] = {}
    monkeypatch.setattr(
        ScriptRunner, "_rip_album_dir", lambda self, step: current["folder"]
    )

    def settled(self: Any, step: Step, folder: Path, grade: Any, **_: Any) -> None:
        result = grade(folder / "x.platterpus.json", report)
        self._record(
            step, Outcome.PASS if result.passed else Outcome.FAIL, result.detail
        )

    monkeypatch.setattr(ScriptRunner, "_grade_when_settled", settled)
    for label, disc, number in (("disc1", SET_ONE, 1), ("disc2", SET_TWO, 2)):
        win._current_disc_id = disc
        _hold_release(win, "set-rel", "Roots", number, 4)
        runner._loop_musicbrainz = disc_roles.MB_KNOWN
        runner._execute(parse(f"classify-disc {label}")[0])
        current["folder"] = folders[label]
        runner._execute(parse("expect-disc-set")[0])
    rows = [r for r in runner._report.steps if r.source == "expect-disc-set"]
    assert [r.outcome for r in rows] == [Outcome.PASS, Outcome.PASS], [
        r.detail for r in rows
    ]
    assert "completes the check" in rows[0].detail
    assert "the total and the album agree" in rows[1].detail
    assert runner._needs_ledger().needs[NEED_SET].by == ("disc1", "disc2")


def test_every_name_the_disc_verbs_read_is_one_the_real_window_sets() -> None:
    import inspect

    from platterpus.ui.main_window import MainWindow

    source = inspect.getsource(MainWindow.__init__)
    for name in ("_current_release_detail", "_current_release_id", "_rip_controls"):
        assert f"self.{name}" in source, name


# --- The estimate counts a rig section only where it runs -----------------------


def test_the_estimate_leaves_out_a_rig_section_on_anyone_else_s_disc() -> None:
    """TASKS R388: a run on anyone else's disc is not told of the hours its rig
    sections will decline; inside the disc loop the disc is not known yet, so
    every section there is counted as before."""
    from platterpus.config import Config
    from platterpus.read_rate import ReadRate
    from platterpus.uiscript import run_estimate, step_costs

    script = "\n".join(
        [
            "log --- R1. the rig's own ---",
            "run-size full",
            f"if-disc is {START} its tracks",
            "wait 600",
            "log --- F. anyone's ---",
            "run-size full",
            "wait 60",
        ]
    )

    def waited(disc: str, text: str = script) -> float:
        est = run_estimate.estimate_run(
            parse(text),
            run_size="full",
            config=Config(),
            track_lengths=step_costs.reference_lengths(),
            rate=ReadRate(3600, 360, 1),
            tick_s=0.2,
            wait_cap_s=600,
            disc_id=disc,
        )
        return est.waits_s

    assert waited(START) == 660 and waited("") == 660
    assert waited(OWN) == 60, "the rig's section is not counted on another disc"
    in_loop = [
        dataclasses.replace(s, source=f"[disc1] {s.source}") for s in parse(script)
    ]
    est = run_estimate.estimate_run(
        in_loop,
        run_size="full",
        config=Config(),
        track_lengths=step_costs.reference_lengths(),
        rate=ReadRate(3600, 360, 1),
        tick_s=0.2,
        wait_cap_s=600,
        disc_id=OWN,
    )
    assert est.waits_s == 660, "the loop's disc is not the one in the drive now"


# --- The real disc loop: a disc that fills nothing runs none of the parts --------


def test_the_real_loop_declines_every_part_on_a_disc_that_fills_nothing(
    qapp: Any,
) -> None:
    """The shipped `discloop` block, one run of it, after Z8: on a disc that
    fills no need (a pressed one-disc album MusicBrainz knows), every part's
    every section is declined by its gate, nothing runs and nothing fails, and
    the run's ledger records each part as declined on that disc. A part whose
    section lost its gate would run a rip here and fail on the stand-in."""
    from platterpus.uiscript import blocks

    text, problem = blocks.block_text("discloop")
    assert text is not None, problem
    steps = _in_a_block(text, "disc1")
    first_part = next(
        i
        for i, s in enumerate(steps)
        if s.verb == "log" and s.joined().startswith("--- Z20. ")
    )
    win = _swap_window(SET_ONE, 12)
    _hold_release(win, "rel-one", "One Disc Album")
    runner, _ = _runner(win)
    runner._reset_disc_needs()
    runner._loop_musicbrainz = disc_roles.MB_KNOWN
    runner._execute(parse("classify-disc disc1")[0])
    for step in steps[first_part:]:
        runner._execute(step)
    rows = runner._report.steps[1:]
    assert len(rows) >= 150, f"floor: only {len(rows)} steps of the parts were run"
    ran = [r for r in rows if r.outcome not in (Outcome.SKIPPED, Outcome.INFO)]
    assert all(
        r.source.split("] ", 1)[-1].split()[0] in ("log", "run-size") for r in ran
    ), [
        (r.source, r.outcome)
        for r in ran
        if not r.source.split("] ", 1)[-1].startswith(("log", "run-size"))
    ][:5]
    # Each of the 19 part sections (Z22 since TASKS R530) opens with its need's
    # gate, which declines it; a rig section's second gate is then declined with
    # the rest.
    gates = [r for r in rows if "] if-disc " in r.source]
    first = [r for r in gates if r.outcome is Outcome.INFO]
    assert len(first) == 19 and len(gates) == 28, (len(first), len(gates))
    skipped = [r for r in rows if r.outcome is Outcome.SKIPPED]
    assert skipped and all(r.declined_by_census for r in skipped)
    assert runner._report.ok, "a disc that fills nothing is declined, never failed"
    entry = runner._needs_ledger().entry("disc1")
    assert entry is not None and not entry.ran
    assert set(entry.declined) == {"set", "unknown", "cdr", "damaged"}


def test_started_is_the_first_release_a_run_without_start_disc_picked(
    qapp: Any,
) -> None:
    """A bundle that sets its disc up with its own `pick-release` (Drive tests,
    Close the console mid-rip) has no `start-disc`: `started` is then the first
    release the run picked, and never overrides `start-disc`'s own."""
    release = disc_roles.RIG_START_RELEASE
    win = _swap_window(START, 14)
    win._current_release_id = release
    runner, _ = _runner(win)
    runner._reset_disc_needs()
    runner._picked_release = None
    assert runner._try_pick_release(("1",)), "an unambiguous disc: nothing to pick"
    assert runner._start_release == release
    runner._start_release = "set-by-start-disc"
    assert runner._try_pick_release(("1",))
    assert runner._start_release == "set-by-start-disc"


def test_the_estimate_counts_a_need_s_part_once_across_the_loop() -> None:
    """No need is filled twice, so a part runs on one disc of the loop at most:
    the estimate counts its section once, however many of the loop's runs carry
    it (TASKS R388), and a section with no gate in every run."""
    from platterpus.config import Config
    from platterpus.read_rate import ReadRate
    from platterpus.uiscript import run_estimate, step_costs

    one_run = "\n".join(
        [
            "log --- Z98. counted in every run ---",
            "run-size full",
            "wait 60",
            "log --- Z99. a part ---",
            "run-size full",
            "if-disc fills set one disc of a set",
            "wait 600",
        ]
    )
    steps = _in_a_block(one_run, "disc1") + _in_a_block(one_run, "disc2")
    est = run_estimate.estimate_run(
        steps,
        run_size="full",
        config=Config(),
        track_lengths=step_costs.reference_lengths(),
        rate=ReadRate(3600, 360, 1),
        tick_s=0.2,
        wait_cap_s=600,
    )
    assert est.waits_s == 60 + 60 + 600, est.waits_s
