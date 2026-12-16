# SPDX-License-Identifier: GPL-3.0-only
"""cyanrip ``.39`` rebuilt's per-track stop lines, read in both forms (round 46 lap 3).

The fork's lap 3 (S5 to S7) gives every new wording in full, and its S32 asks
that 0.7.138 read them in both forms: ``.38``'s, where none prints, and ``.39``'s.
Each wording below is copied from the lap and checked against the fork's source
at ``cyanrip@b01dfff0`` where the lap cites it:

* S5: ``Done; (stopped on request …)``, composed in parts
  (``src/cyanrip_main.c:2472-2503``): where the request landed, the whole reads,
  how many agreed, an overruled agreement, the read kept always, AccurateRip's
  confidence where it matches, the last whole read when it is not the one kept.
* S6: the block's ``Secure re-read:  did NOT converge after %i read%s (stopped on
  request)`` (``src/cyanrip_log.c:1107``), and ``Track %i read with errors.``.
* S7: ``Track %i not read whole: stopped on request before a whole read
  finished`` (``src/cyanrip_main.c:3724``): no block, not a ripping error, not
  counted by ``Rip completed:``.

**A stop on request is the person's choice, never a failure and never a drive
fault**: no line is a ripper error, no surface says the reads "did NOT agree",
and the *unreadable on this drive* verdict (TASKS R49) never counts a stop as a
bound. The sample logs are the fork's ``.37`` golden reference (text only, an
image rip; no audio, Critical rule 8) with ``.39``'s lines put where the source
prints them.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

import pytest

from platterpus import reread_limit
from platterpus.eac_log_export import render_eac_style_log
from platterpus.parsers.cyanrip_log import (
    is_ripper_error_line,
    parse_cyanrip_log,
    secure_rerip_ar_overrule,
    secure_rerip_limit_agreement,
    secure_rerip_limit_kept_read,
    secure_rerip_limit_stop,
    secure_rerip_verdict_converged,
    track_not_read_whole,
)
from platterpus.rip_report import build_report
from platterpus.unreadable_track import judge
from platterpus.verdict import _unconverged_clause

_GOLDEN: Final[Path] = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "cyanrip_fork_golden_reference_r44_dot37.log"
)

#: S5's two examples, verbatim from the lap (the suite's image rips).
_BETWEEN: Final[str] = (
    "Done; (stopped on request between reads, after 1 whole read; at most 1 read "
    "agreed; kept B664A115, read 1 time)"
)
_DURING: Final[str] = (
    "Done; (stopped on request during read 4, after 3 whole reads; at most 2 reads "
    "agreed; kept B664A115, read 2 times; last whole read 2FFECF45, not kept)"
)
#: Every optional part at once, in the source's order (`:2481-2500`).
_EVERY_PART: Final[str] = (
    "Done; (stopped on request between reads, after 3 whole reads; at most 2 reads "
    "agreed; agreement on 0BADF00D overruled by AccurateRip; kept CAFEF00D, read 1 "
    "time, which AccurateRip matches at confidence 12; last whole read 12345678, "
    "not kept)"
)
#: S6's row, two spaces in as the block prints it.
_ROW: Final[str] = (
    "  Secure re-read:  did NOT converge after 3 reads (stopped on request)"
)
#: S7's line.
_NOT_WHOLE: Final[str] = (
    "Track 3 not read whole: stopped on request before a whole read finished"
)


def _dot39_log(done: str = _DURING, *, stop_track_3: bool = True) -> str:
    """The golden rip as ``.39`` prints it with track 2 stopped by ``done`` and,
    unless told not to, track 3 stopped before a whole read finished."""
    text = _GOLDEN.read_text(encoding="utf-8").replace(
        "cyanrip 0.9.4-rc3+platterpus.37 (platterpus-fork-g9c5590a)",
        "cyanrip 0.9.4-rc3+platterpus.39 (platterpus-fork-gb01dfff)",
        1,
    )
    old = (
        "Repeating ripping (0 out of 2 matches for current checksum 07B89F6F)\n\n"
        "Repeating ripping (1 out of 2 matches for current checksum 07B89F6F)\n\n"
        "Done; (2 out of 2 matches for current checksum 07B89F6F)\n"
        "Track 2 read with no error reported.\n"
    )
    new = (
        "Repeating ripping (0 out of 2 matches for current checksum 07B89F6F)\n\n"
        "Repeating ripping (0 out of 2 matches for current checksum 2FFECF45)\n\n"
        "Repeating ripping (1 out of 2 matches for current checksum 07B89F6F)\n\n"
        f"{done}\n"
        "Track 2 read with errors.\n"
    )
    assert text.count(old) == 1, "the golden reference changed under this test"
    text = text.replace(old, new)
    first, second, third, rest = text.split(
        "  Secure re-read:  converged after 3 reads"
    )
    converged = "  Secure re-read:  converged after 3 reads"
    text = first + converged + second + _ROW + third + converged + rest
    if stop_track_3:
        start = text.index(
            "Repeating ripping (0 out of 2 matches for current checksum CC206A3D)"
        )
        end = text.index("Album Loudness Summary:")
        text = f"{text[:start]}{_NOT_WHOLE}\n\n{text[end:]}"
        for was, now in (
            (
                "Secure re-reads: every track converged\n",
                "Secure re-reads: 1 track did not converge (track 2)\n",
            ),
            (
                "Encoder errors: none; 3 tracks encoded\n",
                "Encoder errors: none; 2 tracks encoded\nPartial files:  1 track "
                "(3), read not completed; encoder failures: none\n",
            ),
            (
                "Rip completed:  yes (3 of 3 tracks)",
                "Rip completed:  yes (2 of 3 tracks)",
            ),
        ):
            assert text.count(was) == 1, was
            text = text.replace(was, now)
    return text


# --- S5: the `Done;` line, every part ------------------------------------------


@pytest.mark.parametrize(
    ("line", "point", "during", "whole", "agreed"),
    [
        (_BETWEEN, reread_limit.REQUEST_BETWEEN_READS, None, 1, 1),
        (_DURING, reread_limit.REQUEST_DURING_READ, 4, 3, 2),
        (_EVERY_PART, reread_limit.REQUEST_BETWEEN_READS, None, 3, 2),
    ],
)
def test_the_done_line_is_a_stop_on_request_that_did_not_converge(
    line: str, point: str, during: int | None, whole: int, agreed: int
) -> None:
    assert secure_rerip_verdict_converged(line) is False  # never convergence
    stop = secure_rerip_limit_stop(line)
    assert stop is not None and stop.kind == reread_limit.STOPPED_BY_REQUEST
    assert (stop.request_point, stop.during_read, stop.reads) == (point, during, whole)
    count = secure_rerip_limit_agreement(line, [])
    assert count is not None and (count.most_reads_agreed, count.exact) == (
        agreed,
        True,
    )
    assert not is_ripper_error_line(line)  # the person's choice, not a failure


def test_every_optional_part_is_read_where_it_is_printed() -> None:
    """The overruled agreement and AccurateRip's kept read, read by the same
    readers as on a limit line; `last whole read` is S5's word for `last read`."""
    overrule = secure_rerip_ar_overrule(_EVERY_PART)
    assert overrule is not None and overrule.overruled_crc == "0BADF00D"
    kept = secure_rerip_limit_kept_read(_EVERY_PART)
    assert kept is not None
    assert (kept.crc, kept.reads, kept.accuraterip_confidence, kept.last_read_crc) == (
        "CAFEF00D",
        1,
        12,
        "12345678",
    )
    # The kept clause without AccurateRip is not a read kept on AccurateRip's word.
    assert secure_rerip_limit_kept_read(_DURING) is None
    assert secure_rerip_ar_overrule(_DURING) is None


def test_the_person_s_stop_is_said_in_cyanrips_words() -> None:
    said = [
        reread_limit.request_words(secure_rerip_limit_stop(x))
        for x in (_BETWEEN, _DURING)
    ]
    assert said == [
        "stopped on request between reads, after 1 whole read",
        "stopped on request during read 4, after 3 whole reads",
    ]
    # A limit is not a request, and nothing is not one either.
    limit = secure_rerip_limit_stop(
        "Done; (repeat limit of 3 reads reached; at most 2 reads agreed)"
    )
    assert reread_limit.request_words(limit) == ""
    assert reread_limit.request_words(None) == ""


def test_a_line_naming_a_request_and_a_limit_records_neither() -> None:
    both = "Done; (stopped on request between reads; repeat limit of 3 reads reached)"
    assert secure_rerip_limit_stop(both) is None


# --- S6: the block's row, and the track it describes ----------------------------


def test_the_row_and_the_line_describe_one_stop() -> None:
    log = parse_cyanrip_log(_dot39_log())
    two = next(t for t in log.tracks if t.number == 2)
    assert two.status == "ripped with errors"  # cyanrip's `read with errors.`
    assert two.secure_rerip_converged is False
    stop = two.secure_rerip_limit_stop
    assert stop is not None and stop.kind == reread_limit.STOPPED_BY_REQUEST
    # The row says the whole reads; the `Done;` line says where it landed.
    assert (stop.reads, stop.request_point, stop.during_read) == (
        3,
        reread_limit.REQUEST_DURING_READ,
        4,
    )
    row = secure_rerip_limit_stop(_ROW)
    assert row is not None and row.kind == reread_limit.STOPPED_BY_REQUEST
    assert not is_ripper_error_line(_ROW)


# --- S7: a track not read whole ------------------------------------------------


def test_a_track_not_read_whole_opens_no_block_and_is_named_on_the_log() -> None:
    assert track_not_read_whole(_NOT_WHOLE) == 3
    assert not is_ripper_error_line(_NOT_WHOLE)
    assert secure_rerip_verdict_converged(_NOT_WHOLE) is None
    log = parse_cyanrip_log(_dot39_log())
    assert [t.number for t in log.tracks] == [1, 2]
    assert log.tracks_not_read_whole == (3,)
    # `Rip completed:` does not count it, and the rip completed (S7).
    assert (log.rip_completed, log.rip_completed_tracks, log.rip_completed_total) == (
        True,
        2,
        3,
    )


def test_a_reworded_not_read_whole_line_is_not_guessed() -> None:
    for line in (
        "Track 3 not read whole: stopped on request",
        "Track 3 not read whole: stopped on request before a whole read finished!",
        " Track 3 not read whole: stopped on request before a whole read finished",
        "Track x not read whole: stopped on request before a whole read finished",
    ):
        assert track_not_read_whole(line) is None, line


# --- both forms: `.38`, where none prints ----------------------------------------


def test_a_log_before_39_reads_as_it_always_did() -> None:
    log = parse_cyanrip_log(_GOLDEN.read_text(encoding="utf-8"))
    assert log.tracks_not_read_whole == ()
    assert all(
        not reread_limit.stopped_on_request(t.secure_rerip_limit_stop)
        for t in log.tracks
    )
    eac = render_eac_style_log(log)
    assert "on request" not in eac and "Stopped on request" not in eac
    assert build_report(log)["rip"]["tracks_not_read_whole"] == []


# --- never shown as a failure or a drive fault -----------------------------------


def test_the_eac_layout_log_names_the_request_and_never_the_disc() -> None:
    eac = render_eac_style_log(parse_cyanrip_log(_dot39_log()))
    assert (
        "Copy CRC 07B89F6F  (re-reads stopped on request during read 4, after 3 "
        "whole reads; at most 2 of 3 reads agreed" in eac
    )
    assert (
        "Copy NOT confirmed — re-reads stopped on request before they converged" in eac
    )
    assert (
        "Read stability      : track(s) 2 stopped re-reading on request before the "
        "reads converged" in eac
    )
    assert (
        "Stopped on request  : track(s) 3 not read whole: stopped on request before "
        "a whole read finished, so not ripped" in eac
    )
    assert "did NOT agree" not in eac
    assert "did not read identically" not in eac  # the disc's wording, not this one


def test_the_report_carries_both_stops() -> None:
    report = build_report(parse_cyanrip_log(_dot39_log()))
    assert report["rip"]["tracks_not_read_whole"] == [3]
    two = next(t for t in report["tracks"] if t["number"] == 2)
    assert two["secure_rerip_limit_stop"] == {
        "stopped_by": "request",
        "time_limit_seconds": None,
        "repeat_limit_reads": None,
        "reads": 3,
        "request_point": "during_read",
        "during_read": 4,
    }


def test_a_stop_on_request_is_never_a_bound_of_the_unreadable_verdict() -> None:
    """TASKS R49's verdict needs a bound that ended the re-reads. The person's stop
    is not one: the same track, with paranoia's skips and nothing verifying it,
    is unreadable at the repeat limit and not when the person stopped it."""
    from dataclasses import replace

    two = next(t for t in parse_cyanrip_log(_dot39_log()).tracks if t.number == 2)
    skipped = replace(two, paranoia_counts={"SKIP": 40, "READERR": 2})
    assert judge(skipped) is None
    at_limit = replace(
        skipped,
        secure_rerip_limit_stop=reread_limit.RereadLimitStop(
            kind=reread_limit.STOPPED_BY_REPEAT_LIMIT, repeat_limit_reads=3
        ),
    )
    assert judge(at_limit) is not None, "floor: the same track at a limit is judged"


def test_the_headline_says_the_choice() -> None:
    log = parse_cyanrip_log(_dot39_log())
    clause = _unconverged_clause(list(log.tracks))
    assert clause == (
        "; and track 2 stopped re-reading on request before the reads converged, "
        "so not confirmed either"
    )
