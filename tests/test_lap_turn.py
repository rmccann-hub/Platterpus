# SPDX-License-Identifier: GPL-3.0-only
"""`scripts/lap_turn.py`: who released the last lap, and who holds the next.

The owner's first question for both repos (2026-11-12). The decision is pure
and tested here on every form ``HANDSHAKE-NEXT-LAP`` takes; one test reads this
repository's own laps, so the parser is held to real files and not only to
the shapes written below.
"""

from __future__ import annotations

import re
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from lap_form import _DOCS, _PLACES  # noqa: E402
from lap_turn import Lap, decide, laps_at, parse_lap, render, turn_line  # noqa: E402

US = "platterpus"
THEM = "cyanrip-fork"
_NOW = datetime(2026, 12, 28, 12, 45, tzinfo=UTC)


def _lap(
    r: int, n: int, author: str, next_lap: str, released: bool = True, verdict: str = ""
) -> Lap:
    return Lap(r, n, author, released, next_lap, "test", verdict)


def test_our_released_lap_naming_yours_puts_the_turn_with_the_fork() -> None:
    turn = decide(
        [
            _lap(39, 3, THEM, "4 (yours): your reading of this lap"),
            _lap(39, 4, US, "5 (yours): your reading of this lap and of 0.7.123"),
        ]
    )
    assert turn.last is not None and (turn.last.round, turn.last.lap) == (39, 4)
    assert turn.next_holder == THEM and turn.next_number == 5


def test_their_released_lap_naming_yours_puts_the_turn_with_us() -> None:
    turn = decide([_lap(39, 1, THEM, "2 (yours): your reading of .31")])
    assert turn.next_holder == US and turn.next_number == 2


def test_ours_names_the_author_itself() -> None:
    turn = decide([_lap(38, 15, US, "16 (ours): held for the owner")])
    assert turn.next_holder == US


def test_a_held_lap_does_not_move_the_turn_but_is_listed() -> None:
    """The other side cannot read a held lap, so the turn stays where the last
    RELEASED lap put it, and the held one is named so it is not forgotten."""
    turn = decide(
        [
            _lap(39, 3, THEM, "4 (yours): …"),
            _lap(39, 4, US, "5 (yours): …", released=False),
        ]
    )
    assert turn.last is not None and turn.last.lap == 3
    assert turn.next_holder == US
    assert [(x.round, x.lap) for x in turn.held] == [(39, 4)]


def test_an_old_lap_with_no_release_header_is_history_not_held() -> None:
    turn = decide(
        [_lap(7, 4, THEM, "", released=False), _lap(39, 4, US, "5 (yours): …")]
    )
    assert turn.held == ()


def test_a_released_copy_outranks_a_held_copy_of_the_same_lap() -> None:
    """Our lap on main is released; a stale held copy elsewhere must not hide it."""
    turn = decide(
        [
            _lap(39, 4, US, "5 (yours): …", released=False),
            _lap(39, 4, US, "5 (yours): …", released=True),
        ]
    )
    assert turn.last is not None and turn.last.released
    assert turn.held == ()


def test_a_closing_lap_is_quoted_not_guessed() -> None:
    turn = decide([_lap(38, 18, THEM, "none — round 38 closes on this lap")])
    assert turn.next_holder is None
    assert "round 38 closes" in turn.next_text
    assert "read it" in render(turn, "As of a fetch just now.")


def test_no_released_lap_says_so() -> None:
    turn = decide([_lap(1, 1, US, "2 (yours)", released=False)])
    assert turn.last is None
    assert "No released lap" in render(turn, "")


def test_only_a_lap_file_from_a_known_side_is_a_lap() -> None:
    text = "HANDSHAKE-FROM: platterpus\nHANDSHAKE-READY-TO-READ: yes — released\n"
    assert parse_lap("round-39-lap-04.md", text, "x") is not None
    assert parse_lap("README.md", text, "x") is None
    assert parse_lap("round-39-lap-04.md", "HANDSHAKE-FROM: someone\n", "x") is None
    held = parse_lap(
        "round-39-lap-04.md",
        "HANDSHAKE-FROM: platterpus\nHANDSHAKE-READY-TO-READ: no\n",
        "x",
    )
    assert held is not None and not held.released


def test_this_repositorys_own_laps_give_an_answer() -> None:
    """Read at HEAD, as the script reads origin/main: real files, both folders.

    Floors, so the test cannot pass by finding nothing: dozens of laps, and the
    newest released one must name its next lap in a form the decision reads or
    quotes."""
    laps = laps_at(
        REPO_ROOT,
        "HEAD",
        ("docs/handshake/outbound", "docs/handshake/inbound"),
        "Platterpus",
    )
    assert len(laps) >= 50, f"only {len(laps)} laps read"
    assert {lap.author for lap in laps} == {US, THEM}
    turn = decide(laps)
    assert turn.last is not None and turn.last.released
    assert turn.next_holder in (US, THEM) or turn.next_text


# --- the HANDOFF block's first line (the owner, 2026-11-13) --------------------


def test_our_turn_names_the_lap_the_repo_and_the_lap_expected_back() -> None:
    turn = decide([_lap(39, 5, THEM, "6 (yours): the EAC re-rip read")])
    assert turn_line(turn, now=_NOW) == (
        "HANDOFF from platterpus, 7:45 AM EST (12:45 UTC): my turn to send. Round 39 "
        "lap 6 goes to rmccann-hub/cyanrip platterpus-fork; expecting round 39 lap 7."
    )


def test_after_we_send_it_is_our_turn_to_wait() -> None:
    turn = decide(
        [
            _lap(39, 5, THEM, "6 (yours): …"),
            _lap(39, 6, US, "7 (yours): your GO"),
        ]
    )
    assert turn_line(turn, now=_NOW) == (
        "HANDOFF from platterpus, 7:45 AM EST (12:45 UTC): my turn to wait. Round 39 "
        "lap 6 went to rmccann-hub/cyanrip platterpus-fork; expecting round 39 lap 7."
    )


def test_a_lap_of_ours_written_and_held_is_still_ours_to_send() -> None:
    """The fork cannot read a held lap, so holding it is not waiting."""
    turn = decide(
        [
            _lap(39, 5, THEM, "6 (yours): …"),
            _lap(39, 6, US, "7 (yours): …", released=False),
        ]
    )
    assert turn_line(turn, now=_NOW).endswith(
        "my turn to send. Round 39 lap 6 is written and held, for rmccann-hub/cyanrip "
        "platterpus-fork; expecting round 39 lap 7."
    )


@pytest.mark.parametrize(
    ("ours", "theirs", "back"),
    [
        ("GO", "GO", "round 49 lap 1."),
        ("GO", "OPEN", "round 48 lap 9."),
        ("OPEN", "GO", "round 48 lap 9."),
    ],
)
def test_a_held_lap_that_would_close_the_round_expects_the_next_one(
    ours: str, theirs: str, back: str
) -> None:
    """Round 48 lap 8, our ``GO`` on theirs: no lap 9 comes back."""
    turn = decide(
        [
            _lap(48, 7, THEM, "8 (yours): your GO", verdict=theirs),
            _lap(48, 8, US, "none", released=False, verdict=ours),
        ]
    )
    assert turn_line(turn).endswith(f"; expecting {back}")


def test_from_the_forks_side_the_same_record_reads_the_other_way() -> None:
    turn = decide([_lap(39, 5, THEM, "6 (yours): …")])
    assert turn_line(turn, me=THEM, now=_NOW) == (
        "HANDOFF from fork, 7:45 AM EST (12:45 UTC): my turn to wait. Round 39 lap 5 "
        "went to rmccann-hub/Platterpus main; expecting round 39 lap 6."
    )


def test_a_side_that_owes_a_second_lap_is_waited_for() -> None:
    turn = decide([_lap(39, 5, THEM, "6 (ours): our reading of the run")])
    assert turn_line(turn).endswith(
        "my turn to wait. Round 39 lap 5 came from rmccann-hub/cyanrip "
        "platterpus-fork; expecting round 39 lap 6."
    )


@pytest.mark.parametrize(
    ("month", "said"), [(1, "7:05 PM EST (00:05 UTC)"), (7, "8:05 PM EDT (00:05 UTC)")]
)
def test_the_line_gives_both_clocks_and_the_right_season(month: int, said: str) -> None:
    turn = decide([_lap(39, 5, THEM, "6 (yours): …")])
    now = datetime(2027, month, 9, 0, 5, tzinfo=UTC)
    assert turn_line(turn, now=now).startswith(f"HANDOFF from platterpus, {said}: ")


def test_the_line_is_the_shared_forms_line() -> None:
    """Read back against the block both sides hold (``lap-format.md`` §7).

    Each turn there is, from each side: whatever is filled in, the fixed words of the
    template stay, in order. The template is read from the filed text and from the two
    documents of ours that print it, so none of the three can drift alone.
    """
    held = [path for place in _PLACES if (path := _DOCS / place).is_file()]
    shared = held[0].read_text(encoding="utf-8")
    [template] = [x for x in shared.splitlines() if x.startswith("HANDOFF from <")]
    for ours in ("CLAUDE.md", "docs/cyanrip-handshake.md"):
        assert template in (REPO_ROOT / ours).read_text(encoding="utf-8").splitlines()
    fixed = [re.escape(part) for part in re.split(r"<[^<>]*>", template)]
    # `(<UTC time>): my turn to <send|wait>. Round <n> lap <n> <...>; expecting ...`
    shape = re.compile(r"[^\n]+?".join(fixed))
    turns = [
        decide([_lap(39, 5, THEM, "6 (yours): …")]),
        decide([_lap(39, 5, THEM, "6 (ours): …")]),
        decide([_lap(39, 6, US, "7 (yours): …")]),
        decide([_lap(39, 5, THEM, "6 (yours): …"), _lap(39, 6, US, "7", False)]),
        decide(_closed_round_46()),
    ]
    for turn in turns:
        for side in (US, THEM):
            assert shape.fullmatch(turn_line(turn, me=side)), turn_line(turn, me=side)


def test_a_closing_lap_names_no_turn_rather_than_guessing_one() -> None:
    turn = decide([_lap(38, 18, THEM, "none — round 38 closes on this lap")])
    line = turn_line(turn)
    assert "neither side's turn is named. Round 38 lap 18, by cyanrip-fork" in line
    assert line.startswith("HANDOFF from platterpus, ")


def _closed_round_46() -> list[Lap]:
    return [
        _lap(46, 12, US, "13 (yours): your GO", verdict="GO"),
        _lap(46, 13, THEM, "none in round 46: this lap closes it", verdict="GO"),
    ]


def test_after_a_close_the_next_round_is_the_forks_to_open() -> None:
    """The fork's round 47 lap 1 S15: our handoff of 2026-12-23 said *"NEITHER
    SIDE'S TURN IS NAMED"* over their lap 13, which closed round 46. §1a names the
    opener, so the line can."""
    turn = decide(_closed_round_46())
    assert (turn.next_holder, turn.next_round, turn.next_number) == (THEM, 47, 1)
    assert turn_line(turn).endswith(
        "my turn to wait. Round 46 lap 13 came from rmccann-hub/cyanrip "
        "platterpus-fork and closed round 46; expecting round 47 lap 1."
    )
    assert turn_line(turn, me=THEM).endswith(
        "my turn to send. Round 47 lap 1 goes to rmccann-hub/Platterpus main now that "
        "round 46 is closed; expecting round 47 lap 2."
    )
    assert "Next: round 47 lap 1, held by cyanrip-fork." in render(turn, "")


def test_none_without_both_gos_names_no_opener() -> None:
    """`none` alone is not a close: one side still open, a round with one side's
    laps only, and a closing lap still held each leave the turn unnamed."""
    ours, theirs = _closed_round_46()
    still_open = _lap(46, 12, US, "13 (yours): …", verdict="OPEN")
    assert decide([still_open, theirs]).next_holder is None
    assert decide([theirs]).next_holder is None
    # Their closing lap written and held: the turn is still where our lap put it.
    held = _lap(46, 13, THEM, "none", released=False, verdict="GO")
    turn = decide([ours, held])
    assert (turn.next_holder, turn.next_round, turn.next_number) == (THEM, 46, 13)


def test_every_filed_round_that_closed_with_none_names_the_opener() -> None:
    """Read back over the record: at each closing lap that says `none`, with the
    laps up to it, the answer is the fork's lap 1 of the next round."""
    laps = laps_at(
        REPO_ROOT,
        "HEAD",
        ("docs/handshake/outbound", "docs/handshake/inbound"),
        "Platterpus",
    )
    seen = []
    for last in laps:
        if not (last.released and last.verdict == "GO"):
            continue
        if not last.next_lap.lower().startswith("none"):
            continue
        turn = decide(x for x in laps if (x.round, x.lap) <= (last.round, last.lap))
        if turn.next_holder is not None:
            seen.append(last.round)
            assert (turn.next_holder, turn.next_round, turn.next_number) == (
                THEM,
                last.round + 1,
                1,
            )
    assert len(set(seen)) >= 5 and 46 in seen, sorted(set(seen))


def test_render_puts_the_turn_first() -> None:
    turn = decide([_lap(39, 5, THEM, "6 (yours): …")])
    assert (
        render(turn, "As of a fetch just now.")
        .splitlines()[0]
        .startswith("HANDOFF from platterpus, ")
    )
