"""The auto-fix supersede record: a sidecar, and a reader that must not lose it.

Two obligations, and they pull in opposite directions — which is why both are
tested here rather than trusted to a comment:

1. **The ripper's log stays byte-exact.** cyanrip's log ends with a ``Log FUN512:``
   self-checksum and ``cyanrip --verify-log`` rejects trailing content, so appending
   the addendum shipped a log the ripper called modified on every auto-fixed disc
   (round 7 lap 10, H1).
2. **The supersede stays visible on a re-parse.** That is the *original* bug the
   addendum was written for: the GUI patches from live worker state, so only a
   re-parse from disk ever saw the discarded read's CRCs. A fix that moved the
   record out of the log without teaching the reader about it would have swapped
   one wrong artifact for another.

The sweep at the bottom enforces (2) mechanically, because "remember to use
`read_log_with_addendum`" is a rule, and this project's own history says a rule in
a docstring decays while a rule in a test does not.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest
from evidence_paths import evidence

from platterpus import rip_addendum as ra

_REPO_ROOT = Path(__file__).resolve().parents[1]

_REPO = Path(__file__).resolve().parent.parent
_SRC = _REPO / "src" / "platterpus"
#: Also swept: `scripts/`. **The second half of the same 2026-08-04 miss.** The rule was
#: enforced across `src/` and nowhere else, so the one log reader that lives in `scripts/`
#: — the EAC parity checker, i.e. the tool that answers "are we bit-perfect?" — was outside
#: every guard the rule has. CLAUDE.md §5.o, arriving again: enforce a rule across the
#: codebase, not at the place it was learned.
_SCRIPTS = _REPO / "scripts"


def _swept_roots() -> list[Path]:
    """Every Python file the addendum rule binds. Both roots, so neither can drift."""
    return [*_SRC.rglob("*.py"), *_SCRIPTS.rglob("*.py")]


# --- render_addendum: pure, so it is testable as text -------------------------


def _record(**over: object) -> ra.SupersededTrack:
    base: dict[str, object] = {
        "number": 5,
        "filename": "05 - Roxanne.flac",
        "crc": "E0036697",
        "accuraterip_v1": "F5426D5F — accurately ripped, confidence 12",
        "accuraterip_v2": "9EEB8843 — accurately ripped, confidence 30",
        "accuraterip_offset": "4CCBCF89 — accurately ripped (+450)",
        "secure_reread": "converged after 5 reads",
    }
    base.update(over)
    return ra.SupersededTrack(**base)  # type: ignore[arg-type]  # kwargs are typed above


def test_the_render_carries_every_field_not_just_the_crc() -> None:
    """H5: the appended version named the CRC alone.

    Everything else in the archived per-track block — AccurateRip v1/v2, the
    offset-variant result, the secure-re-read verdict — then went on describing the
    read we deleted. The fork's own table of that rip is the evidence:
    `Accurip v1 7CE3F6E7 → F5426D5F, not superseded`.
    """
    text = ra.render_addendum("accuraterip", [_record()])
    for expected in (
        "E0036697",  # the shipped CRC
        "F5426D5F",  # AR v1, recomputed
        "9EEB8843",  # AR v2, recomputed
        "4CCBCF89",  # AR +450
        "converged after 5 reads",
        "05 - Roxanne.flac",
        "Track 5",
    ):
        assert expected in text, f"{expected!r} missing from the rendered addendum"


def test_the_render_says_why_it_is_a_separate_file() -> None:
    """A reader who finds this file must not have to guess why it exists.

    Specifically: that the ripper's log is deliberately unmodified, and that
    `cyanrip --verify-log` is the reason. Without that sentence the sidecar looks
    like a stray file, and the next person to "tidy up" appends it back.
    """
    text = ra.render_addendum("instability", [_record()])
    assert "verify-log" in text
    assert "BYTE-EXACT" in text or "byte-exact" in text.lower()


def test_an_unrecorded_reason_is_not_reported_as_instability() -> None:
    """A rebuild from a report written before the trigger reached the report
    (0.6.19 to 0.7.108) has no reason to give. Tri-state: it says it does not
    know, rather than naming read instability, which nobody recorded."""
    text = ra.render_addendum("", [_record()])
    assert "did not read consistently" not in text
    assert "did not match AccurateRip" not in text
    assert "did not record why" in text
    assert "did not read consistently" in ra.render_addendum("instability", [_record()])


def test_a_missing_field_renders_as_na_rather_than_being_dropped() -> None:
    """An omitted row silently reads as "unchanged", which is the H5 failure again."""
    text = ra.render_addendum("instability", [_record(accuraterip_v1="", crc="")])
    assert text.count("n/a") >= 2, text


def test_an_empty_track_list_renders_nothing() -> None:
    """An empty file reads as "no supersede happened", not "we had nothing to say"."""
    assert ra.render_addendum("accuraterip", []) == ""


def test_the_trigger_wording_distinguishes_the_two_reasons() -> None:
    ar = ra.render_addendum("accuraterip", [_record()])
    instab = ra.render_addendum("instability", [_record()])
    assert "AccurateRip" in ar
    assert "read consistently" in instab
    assert ar != instab


# --- paths -------------------------------------------------------------------


def test_the_sidecar_sits_beside_the_log_and_keeps_its_stem() -> None:
    path = ra.addendum_path_for("/music/The Police/Classics/Classics.log")
    assert path.parent == Path("/music/The Police/Classics")
    assert path.name == "Classics" + ra.ADDENDUM_SUFFIX


def test_a_folder_containing_a_dot_does_not_lose_part_of_its_path() -> None:
    """`with_suffix` on a full path would; this operates on the name."""
    path = ra.addendum_path_for("/music/v1.2 rips/Album.log")
    assert path.parent == Path("/music/v1.2 rips")
    assert path.name == "Album" + ra.ADDENDUM_SUFFIX


def test_the_sidecar_is_not_a_log_so_log_globs_cannot_pick_it_up() -> None:
    """`rip_files._log_candidates` globs `*.log`.

    A sidecar with a `.log` suffix would be swept as a rip log and parsed as one,
    which is a subtle way to make the album's "which files are mine?" answer wrong.
    """
    assert not ra.ADDENDUM_SUFFIX.endswith(".log")
    assert ra.ADDENDUM_SUFFIX.endswith(".txt")


# --- write + read round trip -------------------------------------------------


def test_write_then_read_folds_the_record_back_in(tmp_path: Path) -> None:
    log = tmp_path / "Album.log"
    log.write_text("cyanrip 0.9.3 (release)\nLog FUN512: abc\n", encoding="utf-8")
    original = log.read_bytes()

    written = ra.write_addendum(log, "accuraterip", [_record()])

    assert written is not None
    assert log.read_bytes() == original, "writing the sidecar modified the log"
    combined = ra.read_log_with_addendum(log)
    assert combined.startswith("cyanrip 0.9.3 (release)")
    assert "E0036697" in combined


def test_write_returns_none_and_creates_nothing_for_an_empty_list(
    tmp_path: Path,
) -> None:
    log = tmp_path / "Album.log"
    log.write_text("x\n", encoding="utf-8")
    assert ra.write_addendum(log, "accuraterip", []) is None
    assert not ra.addendum_path_for(log).exists()


def test_reading_a_log_with_no_sidecar_returns_it_unchanged(tmp_path: Path) -> None:
    """The ordinary case — most rips need no auto-fix — and it must be silent."""
    log = tmp_path / "Album.log"
    log.write_text("cyanrip 0.9.3\n", encoding="utf-8")
    assert ra.read_log_with_addendum(log) == "cyanrip 0.9.3\n"
    assert ra.addendum_text(log) == ""


def test_reading_a_missing_log_yields_empty_rather_than_raising(
    tmp_path: Path,
) -> None:
    assert ra.read_log_with_addendum(tmp_path / "nope.log") == ""


def test_an_empty_sidecar_does_not_append_a_stray_separator(tmp_path: Path) -> None:
    """A zero-byte sidecar is not a supersede, so it must not alter the text.

    Otherwise an interrupted write turns into trailing whitespace in every
    downstream consumer of the log text.
    """
    log = tmp_path / "Album.log"
    log.write_text("cyanrip 0.9.3\n", encoding="utf-8")
    ra.addendum_path_for(log).write_text("   \n", encoding="utf-8")
    assert ra.read_log_with_addendum(log) == "cyanrip 0.9.3\n"


def test_an_unreadable_sidecar_is_recorded_not_swallowed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sidecar that EXISTS and cannot be read is a fact we must not discard.

    Distinct from the missing case, which is normal and silent. If this went quiet
    the shipped CRCs would be missing from every surface with nothing saying why —
    the "we had the fact and discarded it" shape.
    """
    from platterpus import diagnostics

    log = tmp_path / "Album.log"
    log.write_text("cyanrip 0.9.3\n", encoding="utf-8")
    sidecar = ra.addendum_path_for(log)
    sidecar.write_text("something", encoding="utf-8")

    real_read = Path.read_text

    def _boom(self: Path, *args: object, **kw: object) -> str:
        if self == sidecar:
            raise PermissionError("nope")
        return real_read(self, *args, **kw)  # type: ignore[arg-type]  # passthrough

    monkeypatch.setattr(Path, "read_text", _boom)
    # From an empty collector: one that another test left full at its cap
    # cannot grow, and this test would read that as a swallowed failure.
    diagnostics.clear()
    before = len(diagnostics.default_log().items())
    assert ra.read_log_with_addendum(log) == "cyanrip 0.9.3\n"
    after = diagnostics.default_log().items()
    assert len(after) > before, "an unreadable sidecar was swallowed silently"
    assert after[-1].code == "addendum.log_unreadable"


def test_a_failed_write_is_recorded_and_never_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Losing the addendum must not cost a rip whose audio is already correct."""
    from platterpus import diagnostics

    log = tmp_path / "Album.log"
    log.write_text("cyanrip 0.9.3\n", encoding="utf-8")

    def _boom(self: Path, *args: object, **kw: object) -> int:
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_text", _boom)
    diagnostics.clear()  # from empty, as above: a full collector cannot grow
    before = len(diagnostics.default_log().items())
    assert ra.write_addendum(log, "accuraterip", [_record()]) is None
    after = diagnostics.default_log().items()
    assert len(after) > before
    assert after[-1].code == "addendum.write_failed"


# --- the sweep: no log parse may bypass the addendum-aware reader -------------

#: Every function that turns rip-log TEXT into a parsed object. A read that feeds
#: one of these without folding the sidecar in gets checksums for bytes that are
#: not on disk.
_PARSE_FUNCS: frozenset[str] = frozenset(
    {
        "parse_cyanrip_log",
        "parse_rip_log",
        # **ADDED 2026-08-04, and this omission is what let the bug through.** The sweep
        # keyed only on the two full parsers, so a module that opened a rip log and pulled
        # per-track CRCs out of it by ANY other route was not considered a log-parsing
        # module at all — it was invisible, not exempt. `scripts/eac_parity.py` read the
        # log with `decode_log_bytes` and extracted CRCs with `compare_logs`, and reported
        # **13/14 NOT parity** for a rip that was 14/14, because the ripper's log records
        # the read that Platterpus discarded. A wrong answer to the project's headline
        # question, from the project's own tool.
        #
        # The lesson is the trigger, not the file: a sweep that names *some* ways of
        # reading a log will keep missing the next one. These are every entry point that
        # turns log TEXT into per-track CRCs.
        "compare_logs",
        "track_copy_crcs",
    }
)

#: The sanctioned readers.
_SANCTIONED: frozenset[str] = frozenset({"read_log_with_addendum", "with_addendum"})

#: Modules exempt from the sweep, each with a reason. Deliberately tiny: an
#: exemption list that grows is the rule being retired one file at a time.
_EXEMPT: dict[str, str] = {
    # The addendum module itself — it IS the reader.
    "rip_addendum.py": "defines the sanctioned readers",
    # rip_compare re-reads a REPORT (JSON), never a log, and parses log text only
    # from text already handed to it by a caller that used a sanctioned reader.
    "rip_compare.py": "parses text passed in, never a path it opened itself",
}


def _log_parsing_modules() -> list[Path]:
    """Source modules that call a rip-log parser at all."""
    found: list[Path] = []
    for path in sorted(_swept_roots()):
        if path.name in _EXEMPT:
            continue
        source = path.read_text(encoding="utf-8", errors="replace")
        if any(f"{name}(" in source for name in _PARSE_FUNCS):
            found.append(path)
    return found


def test_no_module_parses_a_rip_log_it_read_without_the_addendum() -> None:
    """A module that opens a log AND parses it must use a sanctioned reader.

    Deliberately coarse — module-level, not flow-sensitive — because the precise
    version (does *this* text come from *that* read?) needs dataflow analysis, and a
    matcher narrower than the language it inspects produces confident wrong answers.
    Coarse here means: if you parse a log and you also call `read_text`/`read_bytes`,
    you must name a sanctioned reader somewhere in the file. False *positives* are
    possible and are cheap to resolve (use the reader, or take an exemption with a
    reason); a false negative is the bug shipping again.
    """
    modules = _log_parsing_modules()
    # Floors. A sweep that examined nothing, or found no parse sites, passes by
    # finding nothing.
    assert len(modules) >= 3, (
        f"only {len(modules)} module(s) parse a rip log — the sweep has lost its "
        "subject matter, or a parser was renamed without updating _PARSE_FUNCS"
    )

    offenders: list[str] = []
    checked = 0
    for path in modules:
        source = path.read_text(encoding="utf-8", errors="replace")
        opens_a_file = "read_text(" in source or "read_bytes(" in source
        if not opens_a_file:
            continue  # it parses text handed to it; not this rule's business
        checked += 1
        if not any(name in source for name in _SANCTIONED):
            offenders.append(str(path.relative_to(_REPO)))

    assert checked >= 2, (
        f"only {checked} module(s) both open and parse a log — the second floor: "
        "with fewer than two there is nothing to compare and the sweep is decoration"
    )
    assert not offenders, (
        "these modules read a rip log from disk and parse it without going through "
        f"platterpus.rip_addendum: {offenders}. A re-parse that skips the sidecar "
        "reports the CRCs of bytes the auto-fix deleted — the bug the addendum "
        "exists to prevent, and the trap moving it to a sidecar created."
    )


def test_the_sweep_would_fail_if_a_reader_were_reverted() -> None:
    """Prove the sweep is not vacuous, without editing the source tree.

    Runs the same predicate over a *synthetic* module that reads a log and parses it
    with no sanctioned reader. This project has shipped a detector that passed
    against the very bug it was written for, twice; a sweep whose failure path is
    never exercised is indistinguishable from one that cannot fail.
    """
    fake = (
        "text = Path(p).read_text(encoding='utf-8')\nreturn parse_cyanrip_log(text)\n"
    )
    assert any(f"{name}(" in fake for name in _PARSE_FUNCS)
    assert "read_text(" in fake
    assert not any(name in fake for name in _SANCTIONED), (
        "the synthetic offender accidentally satisfies the sweep, so the sweep's "
        "failure path is untested"
    )


def test_every_exemption_names_a_module_that_exists() -> None:
    """An exemption for a deleted or renamed module silently widens the rule."""
    for name in _EXEMPT:
        assert list(_SRC.rglob(name)), f"exempt module {name} no longer exists"
    for name, reason in _EXEMPT.items():
        assert reason.strip(), f"{name} is exempt with no stated reason"


def test_the_module_never_imports_qt() -> None:
    """It is called from a worker thread and from the pure-ish file layer.

    **Two halves (2026-09-25), because the first version had only the weaker one.**
    Every assertion lived inside the AST walk's `Import`/`ImportFrom` branches, so
    it asserted nothing when the walk yielded none, and — the real gap — it only
    looked at *this* file's import statements. ``import platterpus.ui.rip_progress``
    names no ``PySide6`` and drags all of Qt in behind it; the old test passed
    against exactly that line (revert-probed).

    * **Direct:** the AST walk stays, now counting the import statements it
      examined, with a floor. Five when measured (2026-09-25: ``__future__``,
      ``logging``, ``dataclasses``, ``pathlib``, ``typing``).
    * **Transitive, and behavioural:** import the module in a *fresh* interpreter
      and read ``sys.modules`` afterwards. A fresh one because this test process
      has long since imported Qt for other tests, so an in-process check could not
      tell. That half asserts the property the docstring states — the module does
      not bring Qt in — rather than a proxy for it.
    """
    import subprocess
    import sys

    tree = ast.parse((_SRC / "rip_addendum.py").read_text(encoding="utf-8"))
    examined = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            examined += 1
            assert "PySide6" not in (node.module or "")
        elif isinstance(node, ast.Import):
            examined += 1
            for alias in node.names:
                assert "PySide6" not in alias.name
    assert examined >= 4, (
        f"only {examined} import statements found in rip_addendum.py (5 when "
        "measured) — the walk is not seeing the file's imports"
    )

    probe = (
        "import sys\n"
        f"sys.path.insert(0, {str(_SRC.parent)!r})\n"
        "import platterpus.rip_addendum\n"
        "loaded = sorted(m for m in sys.modules "
        "if m.split('.')[0] in ('PySide6', 'shiboken6'))\n"
        "assert 'platterpus.rip_addendum' in sys.modules\n"
        "print('QT-MODULES:' + ','.join(loaded))\n"
    )
    run = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert run.returncode == 0, (
        f"importing rip_addendum in a fresh interpreter failed "
        f"(exit {run.returncode}):\n{run.stdout}\n{run.stderr}"
    )
    marker = [ln for ln in run.stdout.splitlines() if ln.startswith("QT-MODULES:")]
    assert len(marker) == 1, f"the probe printed no verdict:\n{run.stdout}"
    loaded = marker[0].removeprefix("QT-MODULES:")
    assert loaded == "", (
        f"importing platterpus.rip_addendum loads Qt transitively: {loaded}. It "
        "runs on a worker thread and in the file layer, so nothing it imports may "
        "pull PySide6 in."
    )


# --------------------------------------------------------------------------
# The sidecar FILE is retired (v0.6.4b12); the supersede is not.
#
# The maintainer's question was "why can't you just put the addendum into the
# normal log file?". For cyanrip's log the answer is measurable: it ends with that
# tool's own `Log FUN512:` checksum and `--verify-log` rejects trailing content by
# design — we appended there once and every auto-fixed rip shipped a log the
# ripper itself called modified (round 7 lap 10). Our own EAC-style log could take
# it, but `write_eac_log_after_rip` defaulted to False then (on by default since
# 2026-11-12, and still a user's choice), so most folders had none.
#
# The `.platterpus.json` is always written, is ours, and already held this record
# structurally. So the file was a rendered duplicate — and reading it back from the
# report is what stops this becoming "fixed by making the supersede invisible",
# which this module's own docstring warns against.
# --------------------------------------------------------------------------


def _report_with_replaced_track_5() -> dict:
    """The shape a real report carries for one swapped track.

    Field names taken from a REAL report (the 2026-08-05 rig rip), not invented:
    the offset-variant block's key is `offset_450`, and a first guess of `offset`
    rendered that row as `n/a` while the other three matched — the three-of-four
    result that reads as done.
    """
    return {
        "read_speed": {
            "retried_tracks": [
                {
                    "track": 5,
                    "trigger": "accuraterip",
                    "converged": True,
                    "replaced": True,
                }
            ]
        },
        "tracks": [
            {
                "number": 5,
                "filename": "05 - Track.flac",
                "copy_crc": "6902BCF0",
                "rip_count": 3,
                "secure_rerip_converged": True,
                "accuraterip": {
                    "v1": {
                        "result": "not found",
                        "confidence": None,
                        "local_crc": "7CE3F6E7",
                    },
                    "v2": {
                        "result": "not found",
                        "confidence": None,
                        "local_crc": "268CCD94",
                    },
                    "offset_450": {
                        "result": "matches Accurip DB, confidence 200",
                        "confidence": 200,
                        "local_crc": "4CCBCF89",
                    },
                },
            }
        ],
    }


def test_the_supersede_is_rebuilt_from_the_report_when_no_sidecar_exists(
    tmp_path: Path,
) -> None:
    """The whole point: retiring the file must not retire the fact."""
    log = tmp_path / "Album.log"
    log.write_text("Track 5\n  Copy CRC AAAAAAAA\n", encoding="utf-8")
    (tmp_path / "Album.platterpus.json").write_text(
        json.dumps(_report_with_replaced_track_5()), encoding="utf-8"
    )
    text = ra.addendum_text(log)
    assert ra.ADDENDUM_MARKER in text
    for expected in ("Track 5", "6902BCF0", "4CCBCF89", "converged after 3 reads"):
        assert expected in text, f"the rebuilt block lost {expected!r}: {text}"


def test_the_rebuilt_supersede_says_why_from_a_report_our_producer_wrote(
    tmp_path: Path,
) -> None:
    """Regression (2026-10-19, schema v36): the reason came from a stand-in.

    The fixture above writes ``trigger`` by hand, but the real report had not
    carried it since v0.6.19: ``read_speed_ladder.attempts_to_report`` copied the
    retried-track record field by field and left it out. So the rebuilt block
    said "did not read consistently" of a track re-read because it did not match
    AccurateRip. This builds ``read_speed`` with the real producer instead.
    """
    from platterpus.read_speed_ladder import SpeedAttempt, attempts_to_report

    report = _report_with_replaced_track_5()
    report["read_speed"] = attempts_to_report(
        [SpeedAttempt(1, 0, 2, clean=True)],
        unstable=[],
        retried=[
            {
                "track": 5,
                "trigger": "accuraterip",
                "reripped_z": 2,
                "converged": True,
                "replaced": True,
                "replaced_because": "accuraterip",
            }
        ],
    )
    log = tmp_path / "Album.log"
    log.write_text("Track 5\n", encoding="utf-8")
    (tmp_path / "Album.platterpus.json").write_text(
        json.dumps(report), encoding="utf-8"
    )
    text = ra.addendum_text(log)
    assert "did not match AccurateRip on the first pass" in text, text
    assert "did not read consistently" not in text, text


def test_a_legacy_sidecar_still_wins_over_the_report(tmp_path: Path) -> None:
    """A folder written by an older build keeps its own record.

    That file is what that rip actually shipped, so it outranks anything we would
    render now — otherwise upgrading the app would silently restate history.
    """
    log = tmp_path / "Album.log"
    log.write_text("Track 5\n", encoding="utf-8")
    sidecar = ra.addendum_path_for(log)
    sidecar.write_text("LEGACY SIDECAR CONTENT\n", encoding="utf-8")
    (tmp_path / "Album.platterpus.json").write_text(
        json.dumps(_report_with_replaced_track_5()), encoding="utf-8"
    )
    assert "LEGACY SIDECAR CONTENT" in ra.addendum_text(log)


def test_a_track_that_was_reread_but_NOT_replaced_supersedes_nothing(
    tmp_path: Path,
) -> None:
    """A re-read that did not swap has no superseded values.

    Its original row is still the truth, and emitting a block for it would
    supersede correct data with identical data — noise that reads as a finding.
    """
    report = _report_with_replaced_track_5()
    report["read_speed"]["retried_tracks"][0]["replaced"] = False
    log = tmp_path / "Album.log"
    log.write_text("Track 5\n", encoding="utf-8")
    (tmp_path / "Album.platterpus.json").write_text(
        json.dumps(report), encoding="utf-8"
    )
    assert ra.addendum_text(log) == ""


def test_a_missing_or_corrupt_report_yields_no_block_rather_than_raising(
    tmp_path: Path,
) -> None:
    """Never raises — this backs a best-effort read of somebody's music folder."""
    log = tmp_path / "Album.log"
    log.write_text("Track 5\n", encoding="utf-8")
    assert ra.addendum_text(log) == ""  # no report at all
    (tmp_path / "Album.platterpus.json").write_text("{ not json", encoding="utf-8")
    assert ra.addendum_text(log) == ""
    (tmp_path / "Album.platterpus.json").write_text("[]", encoding="utf-8")
    assert ra.addendum_text(log) == ""


def test_the_rebuilt_block_matches_the_real_rigs_sidecar_fact_for_fact() -> None:
    """Asserted against the COMMITTED artifacts, not against a fixture (§5.u).

    The rig rip shipped both a sidecar and a report. Every superseded fact the
    sidecar carried must come back out of the report alone, or retiring the file
    loses information — which is the one outcome that would make this change wrong.

    Both are read from fixtures (HR-2 moved the folder to the evidence branch): the
    sidecar byte for byte, the report as a slim extract with only `debug.lines`
    (the embedded session log) emptied; this reads nothing but `tracks`.
    """
    artifacts = "docs/handshake/artifacts-round-07-lap-29"
    stem = "round-07-lap-29-rig-rip-g9048082"
    sidecar = evidence(f"{artifacts}/{stem}.platterpus-addendum.txt").read_text(
        encoding="utf-8"
    )
    report = json.loads(
        evidence(f"{artifacts}/{stem}.platterpus.json").read_text(encoding="utf-8")
    )
    rebuilt = ra.render_addendum(
        "accuraterip",
        [
            ra.SupersededTrack(
                number=5,
                filename=next(
                    t["filename"] for t in report["tracks"] if t["number"] == 5
                ),
                crc=next(t["copy_crc"] for t in report["tracks"] if t["number"] == 5),
                accuraterip_v1=ra._render_ar(
                    next(t for t in report["tracks"] if t["number"] == 5)[
                        "accuraterip"
                    ]["v1"]
                ),
                accuraterip_v2=ra._render_ar(
                    next(t for t in report["tracks"] if t["number"] == 5)[
                        "accuraterip"
                    ]["v2"]
                ),
                accuraterip_offset=ra._render_ar(
                    next(t for t in report["tracks"] if t["number"] == 5)[
                        "accuraterip"
                    ]["offset_450"]
                ),
                secure_reread="converged after 3 reads",
            )
        ],
    )
    checked = 0
    # (what the committed sidecar says, what we write now). The one-frame row was
    # relabelled from "+450" to "frame 450" on 2026-09-26, after the sidecar was
    # committed, so its VALUE is compared under each file's own label.
    for sidecar_pattern, rebuilt_pattern in (
        (r"Track (\d+)", r"Track (\d+)"),
        (r"CRC ([0-9A-F]{8})", r"CRC ([0-9A-F]{8})"),
        (r"Secure re-read:\s+(.+)", r"Secure re-read:\s+(.+)"),
        (r"AccurateRip v1:\s+(.+)", r"AccurateRip v1:\s+(.+)"),
        (r"AccurateRip v2:\s+(.+)", r"AccurateRip v2:\s+(.+)"),
        (r"AccurateRip \+450:\s+(.+)", r"AccurateRip frame 450:\s+(.+)"),
    ):
        # Until 2026-12-23 the confidence was written a second time after the
        # ripper's own words, which give it (TASKS R417): that repeat alone goes.
        want = [
            re.sub(r"(confidence (\d+)\b.*) — confidence \2$", r"\1", said)
            for said in re.findall(sidecar_pattern, sidecar)
        ]
        got = re.findall(rebuilt_pattern, rebuilt)
        assert want, (
            f"the committed sidecar has no {sidecar_pattern!r} to compare against"
        )
        assert want == got, f"{rebuilt_pattern!r}: sidecar={want} rebuilt={got}"
        checked += 1
    assert checked == 6, "not every superseded field was compared"


def test_the_one_frame_row_is_labelled_frame_450_not_as_an_offset() -> None:
    """ "+450" reads as a read offset of +450 samples (the §5.bs misreading). The
    row is cyanrip's checksum of frame 450 alone, so it says so, in the words
    round 27 agreed for the EAC-compatible log. Each label still has a space
    before its value: the new label is as long as the old column."""
    text = ra.render_addendum(
        "accuraterip",
        [
            ra.SupersededTrack(
                number=3,
                filename="03.flac",
                crc="3D8FCF0C",
                previous_crc="12345678",
                accuraterip_v1="n/a",
                accuraterip_v2="n/a",
                accuraterip_offset="n/a",
                secure_reread="converged after 3 reads",
            )
        ],
    )
    assert ra.ONE_FRAME_LABEL in text
    assert "+450" not in text
    for line in text.splitlines():
        if line.startswith("      ") and ":" in line:
            label, _, rest = line.strip().partition(":")
            assert line.split(":", 1)[1].startswith(" "), (
                f"no space after {label!r}: {line!r}"
            )


# --- Round 39: two swaps in one rip share one sidecar ---------------------------


def test_a_second_swap_in_one_rip_keeps_the_first_swaps_rows() -> None:
    """Archival Exact can swap twice in one rip: its securing pass (instability)
    and then its album-pass chase (AccurateRip). The sidecar is rewritten whole,
    so the second write must carry the first's rows, and a track swapped twice
    keeps only its newer row, the file on disk."""
    first = [ra.SupersededTrack(number=4, crc="AAAAAAAA")]
    second = [
        ra.SupersededTrack(number=3, crc="59D352DD"),
        ra.SupersededTrack(number=4, crc="BBBBBBBB"),
    ]
    rows, trigger = ra.merged_rows(first, "instability", second, "accuraterip")
    assert [(r.number, r.crc) for r in rows] == [(3, "59D352DD"), (4, "BBBBBBBB")]
    assert trigger == ra.TRIGGER_MIXED
    text = ra.render_addendum(trigger, rows)
    assert "did not read consistently, or did not match AccurateRip" in text
    assert "CRC 59D352DD" in text and "CRC AAAAAAAA" not in text


def test_the_first_swap_of_a_rip_keeps_its_own_trigger() -> None:
    rows, trigger = ra.merged_rows([], None, [ra.SupersededTrack(3)], "accuraterip")
    assert trigger == "accuraterip" and [r.number for r in rows] == [3]
    _rows, same = ra.merged_rows(
        rows, "accuraterip", [ra.SupersededTrack(5)], "accuraterip"
    )
    assert same == "accuraterip"


# --- TASKS R226: the addendum carries a time (the fork's PP-14) -------------------


def test_the_sidecar_says_when_it_was_written_and_when_each_read_began(
    tmp_path: Path,
) -> None:
    """The fork's PP-14: nothing in the addendum said when the supersede
    happened. It now says when it was written, UTC, and per track when the read
    that shipped began (`.27`'s `Kept read began:`)."""
    log = tmp_path / "Album.log"
    log.write_text("cyanrip 0.9.3 (release)\nLog FUN512: abc\n", encoding="utf-8")

    written = ra.write_addendum(
        log, "accuraterip", [_record(read_began="2026-11-25T20:01:02Z")]
    )

    assert written is not None
    text = written.read_text(encoding="utf-8")
    stamp = re.search(r"^Written: (\S+)$", text, re.MULTILINE)
    assert stamp is not None, text
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", stamp.group(1))
    assert re.search(r"Read began:\s+2026-11-25T20:01:02Z", text)
    # The supersede still folds back in with the new rows present.
    assert "E0036697" in ra.read_log_with_addendum(log)


def test_a_read_with_no_recorded_start_says_so_and_a_rebuild_invents_no_time() -> None:
    text = ra.render_addendum("accuraterip", [_record()])
    assert re.search(r"Read began:\s+not recorded by the ripper", text)
    assert "Written:" not in text


def test_the_rebuilt_block_carries_the_report_s_read_start(tmp_path: Path) -> None:
    report = _report_with_replaced_track_5()
    report["tracks"][0]["kept_read_began"] = "2026-11-25T20:01:02Z"
    log = tmp_path / "Album.log"
    log.write_text("Track 5\n", encoding="utf-8")
    (tmp_path / "Album.platterpus.json").write_text(
        json.dumps(report), encoding="utf-8"
    )
    assert "2026-11-25T20:01:02Z" in ra.addendum_text(log)


def test_the_worker_takes_the_read_start_only_when_the_log_read_it() -> None:
    """A `Kept read began:` value the parser could not read as an instant
    (`unrecognised`) is not a time, and is not shown as one."""
    from types import SimpleNamespace

    pytest.importorskip("PySide6")
    from platterpus.workers.rip_worker import RipWorker

    read = SimpleNamespace(
        number=5,
        kept_read_began="2026-11-25T20:01:02Z",
        kept_read_began_state="read",
    )
    odd = SimpleNamespace(
        number=5, kept_read_began="yesterday", kept_read_began_state="unrecognised"
    )
    assert RipWorker._superseded_record(read).read_began == "2026-11-25T20:01:02Z"
    assert RipWorker._superseded_record(odd).read_began == ""


@pytest.mark.parametrize("shown_by", ["the rip", "the rebuilt block"])
def test_an_accuraterip_line_gives_its_confidence_once(shown_by: str) -> None:
    """*"accurately ripped, confidence 128 — confidence 128"* (TASKS R417).

    cyanrip's own words end with the confidence, and both builders of this line
    added it again. A result whose words leave it out still gets it, a shorter
    number inside a longer one is not taken for it, and none reported adds none.
    """
    from types import SimpleNamespace

    from platterpus.parsers.rip_log import AccurateRipResult
    from platterpus.workers.rip_worker import RipWorker

    def shown(result: str, confidence: int | None) -> str:
        if shown_by == "the rebuilt block":
            return ra._render_ar(
                {"local_crc": "3D8FCF0C", "result": result, "confidence": confidence}
            )
        block = AccurateRipResult(1, result, confidence, "3D8FCF0C")
        track = SimpleNamespace(number=3, accuraterip_v1=block)
        return RipWorker._superseded_record(track).accuraterip_v1

    said = "accurately ripped, confidence 128"
    assert shown(said, 128) == f"3D8FCF0C — {said}"
    assert (
        shown("accurately ripped", 128)
        == "3D8FCF0C — accurately ripped — confidence 128"
    )
    assert shown(said, 12) == f"3D8FCF0C — {said} — confidence 12"
    assert shown("not found", None) == "3D8FCF0C — not found"
