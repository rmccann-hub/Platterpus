# SPDX-License-Identifier: GPL-3.0-only
"""The fork's K1, K2 and W (round 45 lap 1 S28; our lap 2 S19 to S21).

The damaged disc's C2 pointers on Z3's ``-P 0`` rip (K1) and on a default-paranoia
``-Z 2`` rip of the same track (K2), laid against paranoia's own error positions
by ``compare-c2-positions``; and one damaged track with ``--stall-secs 2``, its
record's ``read_stalls`` read by ``record-read-stalls`` (W). Both verbs read the
``-j`` record the ``cyanrip`` step before them wrote, off the GUI thread.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Final

from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus import c2_positions
from platterpus.uiscript import damaged_read_verbs as drv
from platterpus.uiscript.find_script import packaged_scripts_dir
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.run_block import expand_run_blocks
from platterpus.uiscript.script import parse

#: One damaged track's row, as `cyanrip-diagnostics/15` writes it: two reads the
#: drive's C2 pointers flagged, two positions paranoia reported (one inside the
#: first flagged read, one outside both), one failed read inside the second.
_ROW: Final[dict[str, object]] = {
    "number": 17,
    "c2_reads": [
        {"lsn": 100, "sectors": 10, "flagged": [1, 2], "flagged_total": 2},
        {"lsn": 500, "sectors": 5, "flagged": [7], "flagged_total": 3},
    ],
    "c2_reads_dropped": 4,
    "c2_refused_reads": 1,
    "error_positions": [
        {"lsn": 105, "kind": "read_error"},
        {"lsn": 900, "kind": "skip"},
    ],
    "failed_reads": [
        {"lsn": 502, "sectors": 1, "sense": None, "sense_reason": "no sense data"}
    ],
    "reads": [{"count": 2}, {"count": 1}],
}


def _record(*rows: dict[str, object]) -> dict[str, object]:
    return {"rip": {"track_state": list(rows)}}


def test_a_track_is_laid_out_against_paranoias_positions() -> None:
    line = c2_positions.track_line(_ROW)
    assert line.startswith("track 17: C2 flagged 2 read(s) (5 byte(s), LSN 100 to 504;")
    assert "4 more the ripper did not list" in line
    assert "refused C2: 1" in line
    # 105 is inside 100..109; 900 is inside neither.
    assert "paranoia reported 2 position(s), 1 inside a C2-flagged read" in line
    # The read at 500 holds none of paranoia's positions.
    assert "1 C2-flagged read(s) hold none of paranoia's positions" in line
    assert "1 failed read(s), 1 inside a C2-flagged read" in line
    assert "reads: 3 in 2 distinct result(s)" in line


def test_a_track_read_without_c2_says_so_and_is_not_counted() -> None:
    row = {"number": 3, "c2_reads": None}
    line = c2_positions.track_line(row)
    assert "no C2 pointers in the record (not_stated)" in line
    assert not c2_positions.any_c2_read([line])
    # A track read WITH C2 that flagged nothing is still a C2 read.
    assert c2_positions.any_c2_read([c2_positions.track_line({"c2_reads": []})])


def test_compare_c2_positions_grades_every_answer() -> None:
    with_c2 = _record(_ROW)
    without = _record({"number": 17, "c2_reads": None})
    outcome, detail = drv.grade_c2(True, with_c2, "")
    assert outcome is Outcome.INFO and "C2 flagged 2 read(s)" in detail
    # Sent, read, and nothing there: the floor (finding nothing is not a pass).
    outcome, detail = drv.grade_c2(True, without, "")
    assert outcome is Outcome.FAIL and "no track in it carries C2" in detail
    # Not sent (a build that does not list it): nothing was measured, said.
    outcome, detail = drv.grade_c2(False, without, "")
    assert outcome is Outcome.INFO and "nothing was measured" in detail
    # No record (a rip killed at its limit writes none): said, never a pass.
    outcome, detail = drv.grade_c2(True, None, "the record x.json was not written")
    assert outcome is Outcome.INFO and "nothing to lay out" in detail


def test_record_read_stalls_reads_the_block() -> None:
    record = {
        "read_stalls": {
            "watched": True,
            "threshold_seconds": 2,
            "count": 7,
            "longest_seconds": 41,
            "longest_track": 18,
            "longest_lsn": 301234,
        }
    }
    line = drv.stalls_line(record)
    assert line == (
        "read_stalls: watched True, threshold s 2, stalls 7, longest s 41, "
        "on track 18, at LSN 301234"
    )
    assert drv.stalls_line({}) == "the record has no read_stalls block"


@settings(max_examples=150, deadline=None)
@given(
    st.recursive(
        st.none() | st.booleans() | st.integers() | st.text(max_size=8),
        lambda inner: (
            st.lists(inner, max_size=4)
            | st.dictionaries(
                st.sampled_from(
                    [
                        "rip",
                        "track_state",
                        "number",
                        "c2_reads",
                        "c2_refused_reads",
                        "error_positions",
                        "failed_reads",
                        "reads",
                        "lsn",
                        "sectors",
                        "flagged",
                        "flagged_total",
                        "count",
                        "read_stalls",
                    ]
                ),
                inner,
                max_size=5,
            )
        ),
        max_leaves=20,
    )
)
def test_the_readers_never_raise(record: object) -> None:
    lines = c2_positions.lay_out(record)
    assert lines and all(isinstance(line, str) for line in lines)
    assert isinstance(drv.stalls_line(record), str)


def test_the_full_run_carries_k1_k2_and_w() -> None:
    """Z3 sends `(read-c2)`; Z15 and Z16 read track 17 and 18; each is read after."""
    text = (packaged_scripts_dir() / "fullacceptance.txt").read_text(encoding="utf-8")
    steps = list(expand_run_blocks(parse(text)).steps)
    lines = [" ".join([s.verb, *s.args]) for s in steps]

    def after(marker: str) -> list[str]:
        at = next(i for i, line in enumerate(lines) if marker in line)
        return lines[at : at + 4]

    z3 = after("-D dcdamagedpzero")
    assert "(read-c2)" in z3[0] and "(diagnostics)" in z3[0]
    assert "compare-c2-positions" in z3
    z15 = after("-D dcdamagedctwo")
    assert all(w in z15[0] for w in ("-Z 2", "-l 17", "(read-c2)", "(diagnostics)"))
    assert "-P" not in z15[0].split(), "K2 reads at the DEFAULT paranoia level"
    assert "compare-c2-positions" in z15
    z16 = after("-D dcdamagedstall")
    assert all(w in z16[0] for w in ("--stall-secs 2", "-l 18", "(diagnostics)"))
    assert "record-read-stalls dcdamagedstall" in z16


def _runner_with(argv: list[str], folder: Path) -> Any:
    from test_uiscript_rip_verbs import _window

    from platterpus.uiscript.runner import ScriptRunner

    win = _window()
    win._config.output_dir = str(folder)
    runner = ScriptRunner(win)
    runner._last_cyanrip_argv = argv
    return runner


def test_the_verbs_read_the_record_off_the_gui_thread(
    qapp: object, tmp_path: Path
) -> None:
    from test_drive_state import _settle

    (tmp_path / "rec.json").write_text(
        json.dumps({**_record(_ROW), "read_stalls": {"count": 2}}), encoding="utf-8"
    )
    argv = ["-N", "-l", "17", "--diagnostics", "rec.json", "--read-c2"]
    runner = _runner_with(argv, tmp_path)
    runner._report.steps.clear()
    runner._execute(parse("compare-c2-positions")[0])
    assert not runner._report.steps, "it must wait on its thread"
    record = _settle(runner)
    assert record.outcome is Outcome.INFO and "C2 flagged 2 read(s)" in record.detail

    runner._execute(parse("record-read-stalls w")[0])
    record = _settle(runner)
    assert (
        record.outcome is Outcome.INFO and record.detail == "w: read_stalls: stalls 2"
    )


def test_the_verbs_refuse_without_a_record_to_read(
    qapp: object, tmp_path: Path
) -> None:
    from test_drive_state import _settle

    runner = _runner_with([], tmp_path)
    runner._execute(parse("compare-c2-positions")[0])
    first = runner._report.steps[-1]
    assert first.outcome is Outcome.ERROR and "no `cyanrip` step" in first.detail
    runner._last_cyanrip_argv = ["-N", "-I"]
    runner._execute(parse("record-read-stalls x")[0])
    second = runner._report.steps[-1]
    assert second.outcome is Outcome.ERROR and "no --diagnostics" in second.detail
    # A record the step never wrote (killed at its limit) is said, not passed.
    runner._last_cyanrip_argv = ["-N", "--diagnostics", "gone.json", "--read-c2"]
    runner._execute(parse("compare-c2-positions")[0])
    third = _settle(runner)
    assert third.outcome is Outcome.INFO and "was not written" in third.detail
