"""TASKS R396: a disc put back to end a swap has its MusicBrainz question answered.

The owner's Full acceptance run of 2026-12-19 (0.7.138) recorded two FAILs for
dialogs no step answered: disc ``PKt4…``, which MusicBrainz does not know, was put
back at L880 to skip the unknown-disc part, its swap ended on the disc ID at
13:20:52Z, and the "Rip as unknown album" offer its lookup opened at 13:20:59Z sat
until the run's 90 s guard closed it, charged to L920; the census's end had left
the reference disc's release picker 91.6 s the same way. Today's disc loop
(``next-disc``, R388) ends the same way, so each test here plays that order
through the runner: the disc's ID first, MusicBrainz's dialog a few ticks later.

The stand-in window and the person are `tests/test_disc_swap.py`'s; the two
dialogs are real ``QDialog`` subclasses named as the product's, which the runner
finds by class name.
"""

from __future__ import annotations

import dataclasses
import time
from pathlib import Path
from types import SimpleNamespace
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

from platterpus import drive_media, drive_tray
from platterpus.adapters.musicbrainz_client import ReleaseDetail, ReleaseSummary
from platterpus.still_moving import DISC_SCAN
from platterpus.uiscript import disc_roles, disc_swap_verbs
from platterpus.uiscript.disc_swap import SETTLE_S
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.runner import _release_picker, _unknown_album_dialog
from platterpus.uiscript.script import Step, parse

START = disc_roles.RIG_START_DISC
UNKNOWN = "unknownCdr000000000000000000-"
OTHER = "anotherKnownDisc00000000000-"
START_RELEASE = "d14a7546-815b-43c6-8af6-35cff6cee1d0"


class ReleasePickerDialog(QDialog):
    """Named as the product's picker; its rows and table as the runner reads them."""

    def __init__(self, mbids: list[str]) -> None:
        super().__init__()
        self._releases = [SimpleNamespace(mbid=m, title=f"t {m[:4]}") for m in mbids]
        self.chosen: list[int] = []
        self._table = SimpleNamespace(
            setCurrentCell=lambda r, _c: self.chosen.append(r)
        )


class UnknownAlbumDialog(QDialog):
    """Named as the product's "Rip as unknown album" offer."""


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    fake = _Clock()
    monkeypatch.setattr(disc_swap_verbs, "_clock", fake)
    return fake


@pytest.fixture(autouse=True)
def trays(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    opened: list[str] = []

    def open_tray(_device: str) -> tuple[bool, str]:
        opened.append("swap-disc")
        return True, ""

    monkeypatch.setattr(drive_tray, "open_tray", open_tray)
    return opened


def _hold(win: Any, mbid: str) -> None:
    summary = ReleaseSummary(mbid=mbid, title="Album", artist_credit="Artist")
    win._current_release_id = mbid
    win._current_release_detail = ReleaseDetail(summary=summary, tracks=())


def _block(text: str, label: str) -> list[Step]:
    return [
        dataclasses.replace(s, line_no=40, source=f"[{label}] {s.source}")
        for s in parse(text)
    ]


def _person_puts_back(
    win: Any, clock: _Clock, disc: str, tracks: int, dialog: QDialog | None
) -> Any:
    """The tray opens; 30 s later ``disc`` goes in; 10 s after its ID, ``dialog``.

    The order the 2026-12-19 run logged: the disc's ID read, then MusicBrainz's
    answer about it (7 s for ``PKt4…``'s offer, 0.5 s for the reference disc's
    picker), so a swap that ends on the ID alone has already ended.
    """
    start = clock.now
    shown: dict[str, float] = {}

    def person(now: float) -> None:
        _wait_for_threads()
        if now - start < 30:
            win._media_watcher.last_status = drive_media.OPEN
            win._current_disc_id, win._current_num_tracks = "", 0
            win._current_release_id = ""
            return
        win._media_watcher.last_status = drive_media.DISC
        win._current_disc_id, win._current_num_tracks = disc, tracks
        read_at = shown.setdefault("read", now)
        if dialog is not None and now - read_at >= 10 and "shown" not in shown:
            shown["shown"] = now
            dialog.show()

    return person


def _left_open() -> list[str]:
    """What the run's 90 s guard would find: a picker or an offer still up."""
    return [type(d).__name__ for d in (_release_picker(), _unknown_album_dialog()) if d]


# --- next-disc: the disc loop ends on a disc put back -------------------------


def test_the_loop_ended_on_the_start_disc_answers_its_picker_with_its_release(
    qapp: Any, clock: _Clock
) -> None:
    """The disc you started with, put back to end the loop: Z17's `pick-release
    started` follows, so its picker is answered with the release E read, which
    leaves that release held for Z17, never Cancel (Z17 would wait 600 s and end
    the run) and never the first row (a release nobody chose)."""
    win = _swap_window(START, 14)
    _hold(win, START_RELEASE)
    runner, _said = _runner(win)
    runner._reset_disc_needs()
    runner._execute(parse("start-disc")[0])
    assert runner._start_release == START_RELEASE
    picker = ReleasePickerDialog(["aaaa-1", "bbbb-2", START_RELEASE, "cccc-4"])
    person = _person_puts_back(win, clock, START, 14, picker)

    _run_steps(runner, _block("next-disc 30\nlog after", "disc1"), clock, person)

    row = runner._report.steps[1]
    assert row.outcome is Outcome.INFO and "the discs are done" in row.detail
    assert "already read was put back" in row.detail
    assert (
        f"answered with the release this run read for it before, {START_RELEASE}"
        in (row.detail)
    )
    assert "(row 3 of 4)" in row.detail
    assert picker.chosen == [2] and picker.result() == QDialog.DialogCode.Accepted
    assert _left_open() == [], "nothing left for the 90 s guard"
    assert runner._report.ok, [r.detail for r in runner._report.steps]


def test_the_loop_ended_on_an_unknown_disc_closes_its_offer_and_says_so(
    qapp: Any, clock: _Clock
) -> None:
    """L880 to L920's shape in today's loop: a disc MusicBrainz does not know,
    already read by this run, put back to end the loop. Its offer is closed by
    the step that ended on it, in that step's row."""
    win = _swap_window(START, 14)
    runner, _said = _runner(win)
    runner._reset_disc_needs()
    runner._swap_seen = [START, UNKNOWN]  # read earlier in the loop
    offer = UnknownAlbumDialog()
    person = _person_puts_back(win, clock, UNKNOWN, 2, offer)

    _run_steps(runner, _block("next-disc 30\nlog after", "disc2"), clock, person)

    row = runner._report.steps[0]
    assert row.outcome is Outcome.INFO, row.detail
    assert f"already read was put back ({UNKNOWN})" in row.detail
    assert (
        "The unknown-album offer its return opened was closed with Cancel "
        "(the loop is over, and no part reads this disc again)."
    ) in row.detail
    assert offer.result() == QDialog.DialogCode.Rejected
    assert _left_open() == []
    assert runner._report.ok


def test_another_known_disc_s_picker_is_cancelled_never_its_first_row(
    qapp: Any, clock: _Clock
) -> None:
    """A disc put back that this run read no release for: Cancel, said so."""
    win = _swap_window(START, 14)
    runner, _said = _runner(win)
    runner._reset_disc_needs()
    runner._swap_seen = [START, OTHER]
    picker = ReleasePickerDialog(["aaaa-1", "bbbb-2"])
    person = _person_puts_back(win, clock, OTHER, 12, picker)

    _run_steps(runner, _block("next-disc 30", "disc2"), clock, person)

    row = runner._report.steps[0]
    assert "closed with Cancel (this run read no release for it;" in row.detail
    assert picker.chosen == [] and picker.result() == QDialog.DialogCode.Rejected


def test_musicbrainz_silent_for_the_disc_put_back_is_said_and_the_loop_ends(
    qapp: Any, clock: _Clock
) -> None:
    """No answer within the settle time: the loop still ends, and says so."""
    win = _swap_window(START, 14)
    runner, _said = _runner(win)
    runner._reset_disc_needs()
    runner._swap_seen = [START, OTHER]
    person = _person_puts_back(win, clock, OTHER, 12, None)

    _run_steps(runner, _block("next-disc 30", "disc2"), clock, person)

    row = runner._report.steps[0]
    assert row.outcome is Outcome.INFO and "the discs are done" in row.detail
    assert f"had not answered for it within {SETTLE_S:.0f}s" in row.detail


def test_a_disc_put_back_with_its_release_held_at_once_waits_for_nothing(
    qapp: Any, clock: _Clock
) -> None:
    """The disc just taken out, put back: the window keeps its release (the app's
    disc return), MusicBrainz asks nothing, and the row adds nothing."""
    win = _swap_window(START, 14)
    runner, _said = _runner(win)
    runner._reset_disc_needs()
    runner._swap_seen = [START, OTHER]
    plain = _person_puts_back(win, clock, OTHER, 12, None)

    def person(now: float) -> None:
        plain(now)
        if win._current_disc_id == OTHER:
            win._current_release_id = "rel-other-held"

    _run_steps(runner, _block("next-disc 30", "disc2"), clock, person)

    row = runner._report.steps[0]
    assert row.detail.endswith("The rest of this block's runs are not run."), row.detail


# --- swap-disc: a census's end, and an optional part skipped -------------------


def test_a_census_ended_on_a_disc_put_back_cancels_its_picker(
    qapp: Any, clock: _Clock
) -> None:
    """The census of 2026-12-19 ended on the reference disc at 13:14:59Z, and its
    picker sat 91.6 s; now the census's own step closes it, as it closes a new
    census disc's."""
    win = _swap_window(OTHER, 12)
    runner, _said = _runner(win)
    runner._swap_seen = [START]
    picker = ReleasePickerDialog(["aaaa-1", "bbbb-2", START_RELEASE, "cccc-4"])
    person = _person_puts_back(win, clock, START, 14, picker)

    _run_steps(runner, parse("swap-disc 30 until-none the next disc"), clock, person)

    row = runner._report.steps[-1]
    assert row.outcome is Outcome.INFO and "the census ended" in row.detail
    assert (
        "The release picker its return opened was closed with Cancel (a census "
        "needs no release)."
    ) in row.detail
    assert picker.result() == QDialog.DialogCode.Rejected
    assert _left_open() == []


def test_an_optional_part_skipped_by_a_disc_put_back_cancels_its_offer(
    qapp: Any, clock: _Clock
) -> None:
    """L880 on 2026-12-19, exactly: `swap-disc 720 optional` for an unknown disc,
    skipped by putting back `PKt4…`, an unknown disc the census had read."""
    win = _swap_window(START, 14)
    runner, _said = _runner(win)
    runner._swap_seen = [START, UNKNOWN]
    offer = UnknownAlbumDialog()
    person = _person_puts_back(win, clock, UNKNOWN, 16, offer)
    steps = parse(
        "log --- Z10. an unknown disc ---\n"
        "swap-disc 30 optional a disc MusicBrainz does not know\n"
        "log the part's steps"
    )

    _run_steps(runner, steps, clock, person)

    row = runner._report.steps[1]
    assert row.outcome is Outcome.INFO and row.detail.startswith("skipped:"), row.detail
    assert (
        "The unknown-album offer its return opened was closed with Cancel (the "
        "part it skipped needs no release)."
    ) in row.detail
    assert offer.result() == QDialog.DialogCode.Rejected
    assert _left_open() == []
    assert runner._report.steps[2].outcome is Outcome.SKIPPED, "declined, not failed"


# --- every swap that ends on a new disc is followed by its release step ---------


def test_every_shipped_swap_that_takes_a_disc_is_followed_by_pick_release() -> None:
    """The other half of R396: L847's `swap-disc 720 back` ended on the disc's ID
    and the steps after it were cyanrip probes, so the reference disc's picker
    (13:18:57Z) sat until the guard closed it at 13:20:27Z, charged to L880. A
    swap that ends on a disc it asked for (not a census, not an optional part)
    leaves MusicBrainz's question to the script's next step, so in every shipped
    script that step must be `pick-release`."""
    folder = Path(__file__).resolve().parents[1] / "src" / "platterpus" / "rig_scripts"
    checked = 0
    for path in sorted([*folder.glob("*.txt"), *folder.glob("blocks/*.txt")]):
        steps = parse(path.read_text(encoding="utf-8"))
        for here, step in enumerate(steps):
            if step.verb != "swap-disc":
                continue
            words = {a.lower() for a in step.args}
            if words & {"until-none", "optional"}:
                continue
            checked += 1
            after = next(
                (s for s in steps[here + 1 :] if s.verb not in {"log", "run-size"}),
                None,
            )
            assert after is not None and after.verb == "pick-release", (
                f"{path.name} L{step.line_no}: `{step.source}` is followed by "
                f"`{after.source if after else 'nothing'}`, so a picker its disc "
                "opens is left for the run's 90 s guard"
            )
    assert checked >= 4, f"only {checked} such swaps found: the sweep found nothing"


# --- A disc whose own titles take minutes to read (issue #738) -----------------


@pytest.mark.parametrize(
    ("script", "says"),
    [
        ("next-disc 30", "'Rip as unknown album' was accepted"),
        ("swap-disc 30 until-none the next disc to count", "closed with Cancel"),
    ],
)
@pytest.mark.parametrize("put_back", [False, True], ids=["new disc", "put back"])
def test_the_wait_for_musicbrainz_starts_when_the_disc_has_been_read(
    qapp: Any, clock: _Clock, script: str, says: str, put_back: bool
) -> None:
    """MusicBrainz does not know the disc, so its own titles are read before the offer.
    On a slow drive that outlasts the two minutes a step waits for an answer: the step
    ended without one, and the offer it had caused was left for the next step.

    The disc is known 30 s in, its lookup takes 10 s, and only then does the second read
    begin: a step that saw one read from the start would never have begun to wait."""
    win = _swap_window(START, 14)
    runner, _said = _runner(win)
    runner._reset_disc_needs()
    runner._swap_seen = [START, OTHER] if put_back else [START]
    offer = UnknownAlbumDialog()
    person = _person_puts_back(win, clock, OTHER, 12, None)
    start = clock.now
    reads_until = start + 40 + 10 * SETTLE_S

    def slowly(now: float) -> None:
        person(now)
        reading = start + 40 <= now < reads_until
        win._disc_info_thread = SimpleNamespace(isRunning=lambda: reading)
        if now >= reads_until + 5 and offer.result() == 0 and not offer.isVisible():
            offer.show()

    _run_steps(runner, _block(script, "disc2"), clock, slowly)

    row = runner._report.steps[0]
    assert "had not answered" not in row.detail, row.detail
    if put_back and script.startswith("next-disc"):
        says = "Cancel"  # a disc put back is not taken for this run's next one
    assert says.lower() in row.detail.lower(), row.detail
    assert _left_open() == [], "the offer was left for the next step"


def test_a_disc_still_being_read_at_the_swaps_limit_is_taken_when_it_is_read(
    qapp: Any, clock: _Clock
) -> None:
    """Put in ten seconds before the limit, in a drive that takes the longest a read is
    let go on: the person was in time, so the step waits for the read to end."""
    win = _swap_window(START, 14)
    runner, _said = _runner(win)
    start = clock.now
    read_at = start + 50 + DISC_SCAN.whole_run_s

    def in_at_the_last_moment(now: float) -> None:
        _wait_for_threads()
        put_in = now - start >= 50
        win._media_watcher.last_status = (
            drive_media.DISC if put_in else drive_media.OPEN
        )
        win._disc_info_thread = SimpleNamespace(
            isRunning=lambda: put_in and now < read_at
        )
        known = now >= read_at
        win._current_disc_id = OTHER if known else ""
        win._current_num_tracks = 12 if known else 0

    script = _block("swap-disc 1 the other disc (12 tracks)", "disc2")
    _run_steps(runner, script, clock, in_at_the_last_moment)

    row = runner._report.steps[0]
    assert row.outcome is Outcome.PASS and OTHER in row.detail, row.detail
    assert clock.now >= read_at


def test_the_runners_own_limit_leaves_room_for_that_read(
    qapp: Any, clock: _Clock
) -> None:
    """The runner's limit is behind the step's own, on the real clock: it ended the step
    three minutes after the swap's limit, with the disc still being read."""
    runner, _said = _runner(_swap_window(START, 14))
    before = time.monotonic()
    runner._execute(_block("swap-disc 1 the other disc (12 tracks)", "disc2")[0])
    _wait_for_threads()
    assert runner._deadline is not None
    room_s = runner._deadline - before
    assert room_s > 60 + DISC_SCAN.whole_run_s + SETTLE_S


def test_a_drive_left_empty_is_not_waited_for_past_the_limit(
    qapp: Any, clock: _Clock
) -> None:
    """The other side of it: with no disc being read, the limit is the limit."""
    win = _swap_window(START, 14)
    runner, _said = _runner(win)
    start = clock.now

    def takes_it_out(_now: float) -> None:
        _wait_for_threads()
        win._media_watcher.last_status = drive_media.OPEN
        win._current_disc_id, win._current_num_tracks = "", 0

    script = _block("swap-disc 1 the other disc (12 tracks)", "disc2")
    _run_steps(runner, script, clock, takes_it_out)

    row = runner._report.steps[0]
    assert row.outcome is Outcome.FAIL and "no new disc" in row.detail, row.detail
    assert clock.now - start <= 70
