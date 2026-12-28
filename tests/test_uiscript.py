"""The in-app script language: parser, vocabulary, and transcript.

**What this feature is for.** The maintainer tests on hardware CI cannot reach,
and the cases that matter most are the ones where *nothing visible happens* — on
2026-08-06 he sat in front of a modal release picker for thirty seconds and
reported "nothing happened that i can see", with no artifact able to say whether
the dialog had been on screen. So: a pasteable batch that drives the real GUI
unattended and hands back a transcript.

**Why the parser gets this much attention.** A script is external input, typed by
a human or copied out of a chat window. `CLAUDE.md`'s rule is literal — validate
every input, visibly — and the specific failure to avoid is a parser that raises
on line 12 of a 60-line batch and destroys the other 59 results. For an
unattended run that is the whole session.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus.uiscript import report as report_mod
from platterpus.uiscript import script as script_mod
from platterpus.uiscript import verbs as verbs_mod
from platterpus.uiscript.report import Outcome, RunReport, StepRecord

# --- The vocabulary is a closed set --------------------------------------


def test_the_vocabulary_is_not_empty_and_every_entry_is_coherent() -> None:
    assert len(verbs_mod.VERBS) >= 15  # floor
    for name, verb in verbs_mod.VERBS.items():
        assert name == name.lower(), f"{name} is not lower-case"
        assert verb.name == name
        assert verb.help.startswith(name), f"{name}'s help must start with the verb"
        assert verb.min_args >= 0
        if verb.max_args is not None:
            assert verb.max_args >= verb.min_args


def test_no_verb_runs_arbitrary_code() -> None:
    """The escape hatch is gone, and it must not come back by the side door.

    `eval` and `call` were reserved with an "allow the unsafe verbs" opt-in and
    never built; the maintainer removed all three on 2026-09-30. This is the
    security boundary, so the names are refused rather than merely absent: one
    reappearing is a review event, and it would need its opt-in back with it.
    """
    forbidden = {"eval", "exec", "call", "python", "shell", "run", "invoke"}
    assert not (forbidden & set(verbs_mod.VERBS)), "an escape-hatch verb returned"
    assert not hasattr(verbs_mod.Verb, "unsafe"), "the unsafe flag came back"


def test_no_destructive_verb_exists() -> None:
    """Named, not merely absent.

    An unattended batch must not be able to eject a disc, delete a rip, run the
    uninstaller or install a dependency — the failure mode of an unattended
    destructive action is unbounded. Asserting the *words* are absent is crude
    and it is exactly the check that fails loudly if someone adds one.

    **One argued exception exists, by a different name: `install-ripper`**
    (2026-10-21, the owner's timed rip of two fork builds). It installs only a
    build our record knows, through the one install function; its refusal of
    anything else is held by `tests/test_ripper_install.py` and
    `tests/test_uiscript_timing_verbs.py`. Nothing on this list moved.
    """
    forbidden = {
        "eject",
        "delete",
        "remove",
        "uninstall",
        "install",
        "reset",
        "wipe",
        "format",
        "quit",
        "exit",
    }
    assert not (forbidden & set(verbs_mod.VERBS)), "a destructive verb was added"


def test_the_reference_is_rendered_from_the_table_not_hand_written() -> None:
    text = verbs_mod.verb_reference()
    for name in verbs_mod.VERBS:
        assert name in text, f"{name} missing from the reference"
    for target in verbs_mod.OPENABLE:
        assert target in text


# --- Parsing --------------------------------------------------------------


def test_a_clean_script_parses_to_the_steps_you_typed() -> None:
    steps = script_mod.parse("# a comment\n\nlog hello there\nopen settings\ncancel\n")
    assert [s.verb for s in steps] == ["log", "open", "cancel"]
    assert all(s.ok for s in steps)
    # Blank and comment-only lines produce NO step: a transcript reading
    # "line 2: blank, OK" helps nobody.
    assert [s.line_no for s in steps] == [3, 4, 5]


def test_quoted_values_survive_spaces_em_dashes_and_brackets() -> None:
    """The real labels, which is the whole reason quoting exists here."""
    steps = script_mod.parse(
        'expect "Output format" "FLAC — Lossless Archival Master [Recommended]"'
    )
    assert len(steps) == 1
    assert steps[0].args == (
        "Output format",
        "FLAC — Lossless Archival Master [Recommended]",
    )


def test_a_hash_inside_a_quoted_value_is_not_a_comment() -> None:
    """Album titles contain '#', and this language exists to set album titles.

    A naive `line.split("#")` would silently truncate the value — silently, which
    is the worst kind: the rip would land in a folder named differently from what
    the script said, and the transcript would agree with itself.
    """
    steps = script_mod.parse('album "Greatest Hits #2 [run #3]"  # trailing comment')
    assert len(steps) == 1
    assert steps[0].args == ("Greatest Hits #2 [run #3]",)


def test_an_unknown_verb_is_reported_against_its_own_line_and_the_rest_still_parses() -> (
    None
):
    """The property that makes an unattended batch worth running."""
    steps = script_mod.parse("log one\nbogus thing\nlog two\n")
    assert len(steps) == 3
    assert steps[0].ok and steps[2].ok
    assert not steps[1].ok
    assert "bogus" in steps[1].error
    assert steps[1].line_no == 2


def test_an_arity_mistake_is_reported_not_raised() -> None:
    steps = script_mod.parse("wait\n")
    assert not steps[0].ok
    assert "at least 1" in steps[0].error


def test_an_unterminated_quote_is_attributed_to_its_line() -> None:
    steps = script_mod.parse('log fine\nalbum "never closed\nlog also fine\n')
    assert steps[0].ok
    assert not steps[1].ok and "unterminated quote" in steps[1].error
    assert steps[2].ok, "one bad line must not poison the rest of the batch"


def test_absurd_input_is_bounded_and_says_so() -> None:
    long_line = "log " + "x" * (script_mod.MAX_LINE_CHARS + 10)
    steps = script_mod.parse(long_line)
    assert not steps[0].ok and "limit" in steps[0].error

    many = "\n".join(["log x"] * (script_mod.MAX_LINES + 50))
    steps = script_mod.parse(many)
    assert len(steps) == script_mod.MAX_LINES + 1
    # Never a silent truncation — the marker is the last step and says so.
    assert "not parsed" in steps[-1].error


@pytest.mark.parametrize(
    "text",
    [
        "",
        "\n\n\n",
        "#",
        '"',
        '""',
        "   ",
        "log",
        "\\",
        "set = =",
        "\x00",
        "eval " + "(" * 200,
    ],
)
def test_the_parser_never_raises_on_any_input(text: str) -> None:
    """It is fed pasted text; a traceback here loses the whole run."""
    script_mod.parse(text)


# --- The parser, as properties ---------------------------------------------
#
# The eleven shapes above are the ones somebody thought of. The parser's
# documented contract is stronger than "does not raise", and each half is
# asserted over generated scripts:
#
#  * **Every line is accounted for.** Blank and comment-only lines produce no
#    step; every other line produces exactly ONE, valid or not, carrying its own
#    line number — so one bad line can never swallow, merge or renumber its
#    neighbours. An executable step names a real verb at a legal arity; a step
#    that cannot run says why.
#  * **What you wrote is what runs.** A line written in the documented grammar
#    (a verb in any case, bare words, "double-quoted values" with spaces, `#` and
#    em dashes in them, a trailing comment) parses to exactly that verb and those
#    values — and `raw_tail`, the verbatim tail the match verbs compare against,
#    re-tokenises to the same values.

#: Whitespace-free, quote-free, hash-free: a bare word in the grammar.
_BARE_WORD = st.one_of(
    st.text(
        alphabet=st.characters(
            exclude_characters='"#', exclude_categories=("Z", "Cc", "Cs")
        ),
        min_size=1,
        max_size=10,
    ),
    # Dense in what the parser treats specially: a "~/" path, "=", ":".
    st.text(alphabet="~/.=:ab", min_size=1, max_size=8),
)
#: Anything but a quote or a backslash (the escape is not part of the documented
#: grammar) or a line break — spaces, `#` and em dashes included.
_QUOTED_VALUE = st.one_of(
    st.text(
        alphabet=st.characters(
            exclude_characters='"\\', exclude_categories=("Cc", "Cs", "Zl", "Zp")
        ),
        max_size=12,
    ),
    # Dense in what a naive splitter would break on: a "#" that is NOT a comment,
    # spaces, an em dash, a "~/" that must still expand on a path verb.
    st.text(alphabet=" #—~/a", max_size=10),
)
_VERB_NAMES: list[str] = sorted(verbs_mod.VERBS)


@st.composite
def _written_line(draw: st.DrawFn) -> tuple[str, str, list[str]]:
    """``(line, verb, values)`` — a line in the documented grammar, and its meaning."""
    name = draw(st.sampled_from(_VERB_NAMES))
    spec = verbs_mod.VERBS[name]
    most = spec.max_args if spec.max_args is not None else spec.min_args + 3
    values: list[str] = []
    written: list[str] = []
    for _ in range(draw(st.integers(spec.min_args, most))):
        if draw(st.booleans()):
            value = draw(_QUOTED_VALUE)
            written.append(f'"{value}"')
        else:
            value = draw(_BARE_WORD)
            written.append(value)
        values.append(value)
    verb = "".join(c.upper() if draw(st.booleans()) else c for c in name)
    if draw(st.booleans()):
        verb = f'"{verb}"'  # a quoted word is one value, the verb included
    gap = draw(st.sampled_from([" ", "  ", "\t", " 　 "]))
    line = draw(st.sampled_from(["", "  ", "\t"])) + gap.join([verb, *written])
    line += draw(st.sampled_from(["", " # a comment", "\t#", ' # with "quotes"']))
    return line, name, values


@settings(max_examples=300, deadline=None)
@given(_written_line())
def test_a_line_in_the_grammar_parses_to_exactly_what_was_written(
    case: tuple[str, str, list[str]],
) -> None:
    line, name, values = case
    steps = script_mod.parse(line)
    assert len(steps) == 1, (line, steps)
    step = steps[0]
    assert step.ok, (line, step.error)
    assert step.verb == name
    spec = verbs_mod.VERBS[name]
    expected = (
        [script_mod.expand_home(v) for v in values] if spec.takes_paths else values
    )
    assert list(step.args) == expected, line
    # The verbatim tail holds exactly the values after the verb, as typed.
    assert script_mod._tokenise(step.raw_tail) == (values, ""), (line, step.raw_tail)


def test_a_quoted_verb_does_not_leak_its_closing_quote_into_the_raw_tail() -> None:
    """Regression (found by the property above, 2026-09-25).

    ``raw_tail`` was cut at ``len(tokens[0])`` — the verb's length AFTER its
    quotes were consumed — so a quoted verb left its last letter and closing
    quote at the front of the tail: ``"expect-cyanrip" Missing …`` compared the
    ripper's output against ``p" Missing …`` and could never match.
    """
    step = script_mod.parse('"expect-cyanrip" Missing "=" in track')[0]
    assert step.ok, step.error
    assert step.raw_tail == 'Missing "=" in track'


def _is_meaningful(line: str) -> bool:
    """A line the parser owes a step for: not blank, not only a comment."""
    if len(line) > script_mod.MAX_LINE_CHARS:
        return True  # reported as too long, whatever it holds
    stripped = line.strip()
    return bool(stripped) and not stripped.startswith("#")


_JUNK_LINE = st.one_of(
    st.just(""),
    st.just("   "),
    st.just("# just a comment"),
    st.just('  # "quoted" comment'),
    st.just('log "never closed'),
    st.just("frobnicate the drive"),
    st.just("ok extra args"),
    st.just('""'),
    st.just("log " + "x" * (script_mod.MAX_LINE_CHARS + 1)),
    st.text(max_size=30),
)


@settings(max_examples=200, deadline=None)
@given(
    st.one_of(
        st.text(
            alphabet=st.characters(codec=None, exclude_categories=()), max_size=200
        ),
        st.lists(
            st.one_of(_written_line().map(lambda case: case[0]), _JUNK_LINE),
            max_size=12,
        ).map("\n".join),
    )
)
def test_every_line_of_any_script_is_accounted_for(text: str) -> None:
    steps = script_mod.parse(text)
    lines = text.splitlines()
    owed = [
        number
        for number, line in enumerate(lines[: script_mod.MAX_LINES], start=1)
        if _is_meaningful(line)
    ]
    if len(lines) > script_mod.MAX_LINES:
        owed.append(script_mod.MAX_LINES + 1)  # the "rest was not parsed" marker
    assert [step.line_no for step in steps] == owed
    for step in steps:
        if step.ok:
            spec = verbs_mod.VERBS[step.verb]
            assert spec.arity_problem(len(step.args)) is None, step
        else:
            assert step.error, f"a step that cannot run must say why: {step}"


# --- The transcript -------------------------------------------------------


def _report(*outcomes: Outcome) -> RunReport:
    return RunReport(
        started_at="2026-08-06T01:00:00Z",
        app_version="0.6.4b12",
        steps=[
            StepRecord(i + 1, f"step {i + 1}", outcome)
            for i, outcome in enumerate(outcomes)
        ],
    )


def test_counts_include_every_category_even_at_zero() -> None:
    """ "0 failures" is a measurement; an absent key reads as "not checked"."""
    tally = _report(Outcome.PASS).counts()
    assert set(tally) == {o.value for o in Outcome}
    assert tally["pass"] == 1 and tally["fail"] == 0


def test_a_run_is_only_ok_when_everything_passed() -> None:
    assert _report(Outcome.PASS, Outcome.PASS).ok
    assert not _report(Outcome.PASS, Outcome.FAIL).ok
    assert not _report(Outcome.PASS, Outcome.ERROR).ok
    assert not _report(Outcome.PASS, Outcome.BLOCKED).ok
    # Swept over EVERY non-GOOD outcome rather than one sample, added with
    # round 18's rename: the old version named one token, so the two states
    # that swapped meaning could have traded places with this still green.
    assert not _report(Outcome.PASS, Outcome.SKIPPED).ok


def test_a_step_this_equipment_cannot_run_neither_fails_the_run_nor_reads_as_a_pass() -> (
    None
):
    """`UNREACHABLE` is forgiven by `ok` and named by every verdict sentence.

    Until 2026-10-06 nothing emitted it, and `ok` counted it as a fault. The
    first producer is `expect-offset-refusal`, which records it on a drive the
    AccurateRip list carries (C4, KDD-41): a step that cannot run there must not
    fail the rig's run, and must not be counted as checked either. So `ok` is
    True, `UNREACHABLE` stays out of `GOOD`, and the RESULT line and the JSON
    say which steps did not run. Both halves are asserted, because either one
    alone is the defect: a False `ok` fails every run on a listed drive, and a
    "all checks passed" claims a refusal nobody saw.
    """
    rep = _report(Outcome.PASS, Outcome.UNREACHABLE)
    assert rep.ok, "a step this equipment cannot run failed the run"
    assert Outcome.UNREACHABLE not in report_mod.GOOD
    assert rep.unreachable == 1
    text = report_mod.render(rep)
    assert "all checks passed" not in text, text
    assert "1 step(s) cannot run on it" in text, text
    assert rep.as_dict()["unreachable_lines"] == [2]
    # The control: a run with none says what it always said.
    clean = _report(Outcome.PASS, Outcome.PASS)
    assert clean.unreachable == 0 and clean.as_dict()["unreachable_lines"] == []
    assert "RESULT: all checks passed" in report_mod.render(clean)
    # And it rescues nothing: a failure beside it still fails the run.
    assert not _report(Outcome.UNREACHABLE, Outcome.FAIL).ok


def test_a_run_that_ended_early_is_never_ok_however_its_steps_went() -> None:
    """A transcript that stops without a verdict reads like one that passed."""
    rep = _report(Outcome.PASS, Outcome.PASS)
    rep.ended_reason = "aborted at line 2"
    assert not rep.ok
    assert "ENDED EARLY" in report_mod.render(rep)


def test_the_transcript_shows_failures_with_their_detail() -> None:
    rep = _report(Outcome.PASS)
    rep.steps.append(
        StepRecord(2, 'expect "Goal" "X"', Outcome.FAIL, detail="found 'Y' instead")
    )
    rendered = report_mod.render(rep)
    assert "FAIL" in rendered
    assert "found 'Y' instead" in rendered
    assert "see failures above" in rendered


def test_the_serialised_shape_carries_everything_the_text_does() -> None:
    """It is embedded in the rip JSON, where nothing else explains the run."""
    rep = _report(Outcome.PASS, Outcome.FAIL)
    rep.ended_reason = "stopped by the user"
    rep.artifact_dir = "/tmp/run-1"
    data = rep.as_dict()
    assert data["ended_reason"] == "stopped by the user"
    assert data["artifact_dir"] == "/tmp/run-1"
    assert data["ok"] is False
    assert data["counts"]["fail"] == 1
    assert len(data["steps"]) == 2
    assert data["steps"][0]["outcome"] == "pass"


#: The scripts that ship inside the package, read from the tree rather than from
#: a remembered size: the defect below was a comment's belief about how large a
#: script is, and the fix must not be another one.
_SHIPPED_SCRIPTS: Path = (
    Path(__file__).resolve().parents[1] / "src" / "platterpus" / "rig_scripts"
)

#: The cap before 2026-09-27. Only the floor below uses it: a population of
#: scripts that all fit under the OLD cap could not have caught the defect.
_OLD_CAP: int = 20_000


def test_every_shipped_script_reaches_report_json_whole() -> None:
    """TASKS: `report.json` kept 29% of the acceptance script it ran.

    `MAX_SOURCE_CHARS` was 20,000 under a comment saying it "only ever fires on
    an accident", against a 69,020-character `fullacceptance.txt`. The elision
    was counted, so it was not silent, but a report that cannot show what was
    asked of steps 300 onwards does not let its reader reproduce them. Every
    script we ship must now go in verbatim, and this fails when one outgrows the
    cap, so raising it is a decision.
    """
    scripts = sorted(_SHIPPED_SCRIPTS.glob("*.txt"))
    assert len(scripts) >= 5, f"only {len(scripts)} shipped script(s) found"
    sizes: dict[str, int] = {}
    for path in scripts:
        text = path.read_text(encoding="utf-8")
        sizes[path.name] = len(text)
        carried = RunReport("t", "v", script_source=text).as_dict()["script_source"]
        assert isinstance(carried, str), "the key changed type, a report schema move"
        assert carried == text, (
            f"{path.name} ({len(text)} characters) is cut in report.json; "
            f"MAX_SOURCE_CHARS is {report_mod.MAX_SOURCE_CHARS}"
        )
    assert max(sizes.values()) > _OLD_CAP, (
        f"no shipped script is over the old {_OLD_CAP}-character cap ({sizes}), so "
        "this test can no longer tell the old cap from the new one"
    )


def test_a_source_over_the_cap_keeps_head_and_tail_and_counts_the_gap() -> None:
    """Anything bigger than the cap is still bounded, and never silently."""
    cap = report_mod.MAX_SOURCE_CHARS
    text = "HEAD-MARKER" + "x" * (2 * cap) + "TAIL-MARKER"
    carried = RunReport("t", "v", script_source=text).as_dict()["script_source"]
    assert isinstance(carried, str)
    kept = cap // 2
    dropped = len(text) - 2 * kept
    assert carried.startswith("HEAD-MARKER"), "the head was lost"
    assert carried.endswith("TAIL-MARKER"), "the tail was lost"
    assert f"[{dropped} characters omitted]" in carried, "the elision is not counted"
    # The cap plus the one marker line: the bound is on what reaches the JSON.
    assert len(carried) <= cap + 64, f"{len(carried)} characters kept"


def test_a_whole_look_at_a_disc_is_carried_uncut() -> None:
    """A `cyanrip -I` of a 16-track disc printed 23,083 characters on 2026-12-28, and
    its middle was cut: the raw re-read the test was made for (TASKS R471)."""
    from platterpus.uiscript.runner import _bounded_output

    look = "\n".join(f"    track line {n}: {'x' * 40}" for n in range(400))
    assert 23_000 < len(look) < 26_000, "the premise moved"
    assert _bounded_output(look) == look


# --- The names the runner will resolve at RUN time ------------------------


def test_every_openable_dialog_names_a_real_method(qapp) -> None:
    """A typo here fails in front of an unattended batch, which is the worst moment.

    Not hypothetical: five of these seven were guessed wrong on the first attempt
    — `open_settings_dialog`, `open_about_dialog`, `open_diagnostics_dialog`,
    `open_user_guide`, `open_drive_setup_dialog`, not one of which exists. They
    were caught by running this check, not by reading the code.
    """
    from platterpus.ui.main_window import MainWindow

    assert len(verbs_mod.OPENABLE) >= 5  # floor
    missing = [
        f"{target} -> {method}"
        for target, method in verbs_mod.OPENABLE.items()
        if not hasattr(MainWindow, method)
    ]
    assert not missing, f"OPENABLE names methods MainWindow does not have: {missing}"


# --- The straight passthrough is filtered ---------------------------------
#
# The maintainer's question, which found a bug: "does all pass through platterpus
# to cyanrip (filtered), or do any do a straight pass to cyanrip bypassing
# platterpus? ... if there is a straight pass through there should likely be a
# sanitation check for the values."
#
# The answer was the second. The app's own rip argv goes through
# `assert_metadata_lookup_disabled` at cyanrip_backend.py:279 -- ONE chokepoint --
# and the `cyanrip` script verb bypassed it entirely as first written.


def test_a_scripted_rip_without_dash_N_is_refused() -> None:
    """The failure this prevents is a hang, not a wrong result.

    Without `-N`, cyanrip runs its own MusicBrainz lookup, which can block on an
    interactive prompt with no terminal attached. An unattended batch would hang
    forever — the exact thing this feature exists to prevent.
    """
    refusal = script_mod.sanitise_cyanrip_args(["-d", "/dev/sr0", "-o", "flac"])
    assert refusal is not None
    assert "-N" in refusal


def test_the_guard_is_delegated_not_restated() -> None:
    """The refusal text comes from the real chokepoint, not a copy of its rule.

    A second implementation of a safety check is a second thing to drift; if the
    chokepoint's wording or logic changes, this follows automatically.
    """
    from platterpus.adapters.cyanrip_backend import (
        RipError,
        assert_metadata_lookup_disabled,
    )

    try:
        assert_metadata_lookup_disabled(["cyanrip", "-o", "flac"])
        raise AssertionError("the chokepoint should have refused this")
    except RipError as exc:
        canonical = str(exc)
    assert script_mod.sanitise_cyanrip_args(["-o", "flac"]) == canonical


def test_only_print_and_exit_flags_are_exempt_from_the_N_requirement() -> None:
    """`--version` and `--help` print and exit; demanding `-N` of them would be
    a rule applied past its own reason.

    This test previously also asserted that ``-x`` was exempt, and its passing is
    what made the wrong exemption look verified for a whole release. It was
    measuring my belief about the flag rather than the fork's contract: their
    published provider contract lists ``-x`` and ``-j`` under **Ripping options**
    (rows 40 and 42 of the round-7 lap-39 artifact), not under the metadata
    options where the non-ripping ``-I``/``-J`` live. A list checked against
    itself is consistent, not verified.
    """
    for probe in (["--version"], ["-v"], ["--help"], ["-h"]):
        assert script_mod.sanitise_cyanrip_args(probe) is None, probe


def test_a_rip_modifier_is_not_a_probe_even_though_it_probes() -> None:
    """``-x`` measures the drive cache *before ripping*; ``-j`` records a rip.

    Bare, they are rips with cyanrip's own MusicBrainz lookup ENABLED, which can
    block on an interactive prompt with no terminal attached — the exact
    unattended hang this sanitiser exists to prevent. The fork's own probe
    invocation carries ``-N``, and so does every ``-x`` call site in this repo.
    """
    for rip_modifier in (["-x"], ["--cache-probe"], ["-j", "/tmp/diag.json"]):
        refusal = script_mod.sanitise_cyanrip_args(rip_modifier)
        assert refusal is not None, f"{rip_modifier} was waved through as a probe"
        assert "-N" in refusal
    # With -N they are fine — the flag is not banned, the missing guard was.
    #
    # The `-D` value is filler and used to read `/tmp/s`, which was never a
    # meaningful thing to pass: `-D` is cyanrip's **folder naming scheme**
    # (`cyanrip_main.c:1603`, "Directory naming scheme"), not an output directory,
    # so an absolute value there is the write-outside-the-folder hazard the argv
    # chokepoint now refuses. A relative scheme keeps this test about what it is
    # named for — that a rip modifier is not a probe.
    assert (
        script_mod.sanitise_cyanrip_args(
            ["-x", "-D", "{album_artist}/{album}", "-o", "flac", "-N"]
        )
        is None
    )
    assert (
        script_mod.sanitise_cyanrip_args(
            ["-d", "/dev/sr0", "-I", "-N", "-A", "-U", "-x"]
        )
        is None
    )


def test_one_probe_flag_does_not_exempt_a_whole_rip_command_line() -> None:
    """The exemption is a property of the ENTIRE argv, not of any one argument.

    Written as ``any(...)`` it meant a single ``-v`` anywhere waved through
    everything after it, so ``cyanrip -v -d /dev/sr0 -o flac`` — a full rip of
    the inserted disc with metadata lookup on — was classified as a probe.
    """
    refusal = script_mod.sanitise_cyanrip_args(["-v", "-d", "/dev/sr0", "-o", "flac"])
    assert refusal is not None, "a probe flag smuggled a whole rip past the guard"
    assert "-N" in refusal


def test_an_empty_argv_is_not_a_probe() -> None:
    """``all()`` over an empty sequence is True, which would have made a bare
    ``cyanrip`` with no arguments the most exempt invocation of all."""
    assert script_mod.sanitise_cyanrip_args([]) is not None


def test_a_newline_in_an_argument_is_refused_as_log_forgery() -> None:
    """Not shell injection — we never use a shell. Log forgery.

    cyanrip writes its argv into an archival log, and a newline could fabricate a
    second line in a document whose entire purpose is being trustworthy evidence.
    """
    refusal = script_mod.sanitise_cyanrip_args(
        ["-N", "-a", "album=x\nInvoked as: lies"]
    )
    assert refusal is not None
    assert "line break" in refusal


#: Every character Python itself treats as a line boundary, derived rather than
#: listed, so a character added to that set in a future Python is covered too.
_LINE_BREAKS: tuple[str, ...] = tuple(
    chr(code) for code in range(0x110000) if len(f"a{chr(code)}b".splitlines()) > 1
)


def test_every_line_break_python_knows_is_refused_not_only_newline() -> None:
    """Regression, 2026-09-25 (TASKS E12): only `\n`, `\r` and NUL were refused,
    so a vertical tab, form feed, record separator, NEL or U+2028 started a new
    line in a viewer of the archival log and passed."""
    assert len(_LINE_BREAKS) >= 10, _LINE_BREAKS  # floor: the set did not vanish
    # No `:` or `=` in the value: either would be refused by the tag-syntax check
    # further down for a different reason, and the revert probe showed this test
    # passing on that reason alone (2026-09-25). The message pins the right one.
    for ch in _LINE_BREAKS:
        refusal = script_mod.sanitise_cyanrip_args(
            ["-N", "-a", f"album=x{ch}Invoked as lies"]
        )
        assert refusal is not None and "line break" in refusal, repr(ch)


def test_ordinary_text_is_not_refused_by_the_wider_rule() -> None:
    assert (
        script_mod.sanitise_cyanrip_args(["-N", "-a", "album=Café Ñ 日本 — «x»"])
        is None
    )


def test_a_malformed_consumer_tag_is_refused_by_the_same_delegation() -> None:
    refusal = script_mod.sanitise_cyanrip_args(["-N", "--consumer", "bad tag"])
    assert refusal is not None
    assert "whitespace" in refusal


def test_absurd_argv_is_bounded() -> None:
    assert script_mod.sanitise_cyanrip_args(["-N"] + ["-x"] * 100) is not None
    assert script_mod.sanitise_cyanrip_args(["-N", "x" * 5000]) is not None


def test_a_well_formed_rip_argv_is_allowed() -> None:
    """The floor: a sanitiser that refused everything would pass every test above."""
    assert (
        script_mod.sanitise_cyanrip_args(["-N", "-d", "/dev/sr0", "-o", "flac"]) is None
    )


def test_the_verb_table_and_the_runner_agree_about_what_works() -> None:
    """The sweep that would have caught the gap the moment it opened.

    The table advertises 25 verbs; the runner implemented 12, and the other 13
    parsed, arity-checked, passed the unsafe gate and then failed at RUN time.
    That is `docs/testing.md` §5.p — *a documented capability is not a
    capability* — and for an unattended batch it means dying mid-run against a
    reference that promised the command would work.

    Asserted in BOTH directions: a verb flagged implemented must have a handler,
    and a handler must not exist for a verb flagged otherwise. One direction
    alone would let the flag rot into permanent pessimism once the verbs land.
    """
    from platterpus.uiscript.runner import ScriptRunner

    def has_handler(name: str) -> bool:
        return hasattr(ScriptRunner, f"_do_{name.replace('-', '_')}")

    wrong = [
        f"{name}: table says implemented={verb.implemented}, "
        f"handler {'exists' if has_handler(name) else 'missing'}"
        for name, verb in verbs_mod.VERBS.items()
        if verb.implemented != has_handler(name)
    ]
    assert not wrong, "the verb table and the runner disagree:\n  " + "\n  ".join(wrong)


def test_the_reference_marks_unimplemented_verbs_in_capitals() -> None:
    """A user reads this while choosing what to put in an unattended batch."""
    text = verbs_mod.verb_reference()
    unimplemented = [n for n, v in verbs_mod.VERBS.items() if not v.implemented]
    if not unimplemented:  # the happy future; the assertion below still holds
        return
    assert "NOT YET IMPLEMENTED" in text
    for name in unimplemented:
        # `name + " "`, not `name` — otherwise `expect` matches the
        # `expect-cyanrip` line, which IS implemented, and the assertion passes
        # against the wrong row. Exactly the substring collision the surface
        # audit flagged for the label resolver, walked into here in the test
        # written to guard against sloppiness.
        line = next(ln for ln in text.splitlines() if ln.strip().startswith(name + " "))
        assert "NOT YET IMPLEMENTED" in line, f"{name} is advertised as working"


# --- ~ in a path -------------------------------------------------------------
#
# Found by validating the cyanrip fork's returned round-8 joint script: their C6
# test passes `--verify-log ~/Music/…` with a path that contains both a home
# reference and spaces. Nothing downstream expanded the `~`, so cyanrip would
# have been handed a file name starting with a literal tilde, failed to open it,
# and exited 1 — which is exactly what the test asserts. It would have gone green
# while proving nothing about foreign-log refusal.


def test_a_tilde_path_reaches_the_ripper_expanded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HOME", "/home/rig")
    steps = script_mod.parse("cyanrip -N --verify-log ~/Music/rip.log")
    assert steps[0].args == ("-N", "--verify-log", "/home/rig/Music/rip.log")


def test_quoting_a_path_does_not_cost_you_the_expansion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The case that actually occurs, and the reason this diverges from a shell.

    Every real album folder under ``~/Music`` has spaces in it, so the operator
    must quote — and in bash quoting is precisely what makes ``~`` literal. Both
    spellings would fail silently, in opposite ways.
    """
    monkeypatch.setenv("HOME", "/home/rig")
    steps = script_mod.parse('rig-check "~/Music/The Police/Every Breath - Archive"')
    assert steps[0].args == ("/home/rig/Music/The Police/Every Breath - Archive",)


def test_free_text_verbs_keep_their_tilde(monkeypatch: pytest.MonkeyPatch) -> None:
    """The floor on the blast radius. `expect-cyanrip` carries a MATCH PATTERN,
    and rewriting one would turn an assertion into a different assertion that
    still reports itself as passing."""
    monkeypatch.setenv("HOME", "/home/rig")
    steps = script_mod.parse("log ~/note\nexpect-cyanrip ~/pattern")
    assert steps[0].args == ("~/note",)
    assert steps[1].args == ("~/pattern",)


def test_a_tilde_inside_a_value_is_left_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only a leading `~/` (or a lone `~`) is a home reference. A tag value like
    `album=~untitled~` is text, and expanding inside it would corrupt a tag."""
    monkeypatch.setenv("HOME", "/home/rig")
    steps = script_mod.parse("cyanrip -N -a album=~untitled~")
    assert steps[0].args == ("-N", "-a", "album=~untitled~")


def test_expansion_is_declared_per_verb_and_the_declaration_is_reachable() -> None:
    """Revert-proof for the wiring rather than the function: `expand_home` could
    be perfect and unused. Assert both that the flag is set where it is needed and
    that it is NOT set on the free-text verbs, so a later blanket `takes_paths`
    would fail here rather than silently widening the rewrite."""
    assert verbs_mod.VERBS["cyanrip"].takes_paths
    assert verbs_mod.VERBS["rig-check"].takes_paths
    assert verbs_mod.VERBS["set"].takes_paths
    assert not verbs_mod.VERBS["log"].takes_paths
    assert not verbs_mod.VERBS["expect-cyanrip"].takes_paths
    assert not verbs_mod.VERBS["album"].takes_paths


def test_expand_home_never_raises_without_a_home(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A rig script runs from a service context often enough that an unset $HOME
    is real. Returning the token unchanged fails visibly at the tool; raising here
    would take the whole batch down at parse time."""
    monkeypatch.delenv("HOME", raising=False)
    monkeypatch.delenv("USERPROFILE", raising=False)
    assert script_mod.parse("cyanrip -N --verify-log ~/x.log")[0].error == ""


# --- --verify-log: the app does it, so a script must be able to --------------


def test_verify_log_alone_is_allowed_because_our_own_adapter_does_exactly_this() -> (
    None
):
    """`ripper_log_verify` has built `[cyanrip, --verify-log, <path>]` with no
    `-N` since v0.6.x, and correctly — there is no metadata lookup to disable on
    a path that only checksums a text file. Refusing it from a script meant the
    test surface could not exercise what the product does."""
    assert script_mod.sanitise_cyanrip_args(["--verify-log", "/tmp/rip.log"]) is None
    assert script_mod.sanitise_cyanrip_args(["-Y", "/tmp/rip.log"]) is None


def test_the_production_adapter_really_does_omit_dash_N() -> None:
    """The floor under the test above. If the adapter started passing `-N`, the
    justification for this exemption would be gone and nothing else would say so
    — the argument would keep citing an adapter that no longer behaves that way.
    Answer from the artifact, and name which one (`CLAUDE.md`) — and the artifact
    is the argv the adapter actually hands its runner, not its source text.

    **Behavioural, not an exact-source-string match (2026-09-25).** The first
    version asserted that ``"[binary, VERIFY_LOG_FLAG, str(path)]"`` appeared in
    the adapter's source. That is satisfied by a comment beside a call that sends
    ``-N`` anyway (revert-probed: ``# was: [binary, VERIFY_LOG_FLAG, str(path)]``
    above ``[binary, "-N", VERIFY_LOG_FLAG, str(path)]`` passed), and it fails on
    a harmless reformat. So this runs `verify_rip_log` with a recording stand-in
    runner and asserts on the argv it received: no ``-N``, exactly
    ``[binary, --verify-log, <log>]`` — and that this exact argv, minus the
    binary, is one the script surface's exemption waves through. That last clause
    ties the exemption to what the adapter does, which is the claim the exemption
    rests on.
    """
    from pathlib import Path

    from platterpus.adapters import ripper_log_verify
    from platterpus.adapters.tool_run import ToolRun
    from platterpus.cyanrip_cli import VERIFY_LOG_FLAG

    log_path = (
        Path(__file__).resolve().parents[1]
        / "output_reference"
        / "cyanrip_fork_flac"
        / "cyanrip_fork_police_classics.log"
    )
    assert log_path.is_file(), f"missing corpus log {log_path}"

    sent: list[list[str]] = []

    def _recording(argv: list[str]) -> ToolRun:
        sent.append(list(argv))
        return ToolRun(exit_code=0, argv=tuple(argv))

    ripper_log_verify.verify_rip_log(log_path, "cyanrip", runner=_recording)
    assert len(sent) == 1, f"expected one verifier invocation, got {sent}"
    argv = sent[0]
    assert "-N" not in argv, (
        f"the verify-log adapter now sends -N ({argv}); the exemption in "
        "verbs.FILE_ONLY_FLAGS cites an adapter that no longer behaves that way — "
        "re-derive it instead of leaving its reason stale"
    )
    assert argv == ["cyanrip", VERIFY_LOG_FLAG, str(log_path)], (
        f"the verify-log argv has changed shape: {argv}. Re-derive the exemption "
        "in verbs.FILE_ONLY_FLAGS instead of leaving its reason stale"
    )
    assert script_mod.sanitise_cyanrip_args(argv[1:]) is None, (
        f"the script surface refuses the exact argv the product sends ({argv[1:]}),"
        " so a script cannot exercise what the app does"
    )


@pytest.mark.parametrize(
    "args",
    [
        ["--verify-log", "/tmp/rip.log", "-d", "/dev/sr0"],
        ["-d", "/dev/sr0", "--verify-log", "/tmp/rip.log"],
        ["--verify-log", "/tmp/rip.log", "-o", "flac"],
        ["--verify-log"],
        ["--verify-log", "-d"],
    ],
)
def test_the_exemption_covers_the_shape_not_the_flag(args: list[str]) -> None:
    """The companion question: can this be satisfied by the WRONG thing?

    An exemption keyed on "the argv mentions --verify-log" would wave through a
    full rip that happens to carry it — the same `any`-instead-of-`all` mistake
    that made `cyanrip -v -d /dev/sr0 -o flac` read as a probe. The shape is
    checked: exactly the flag, exactly one non-flag operand, nothing else.
    """
    assert script_mod.sanitise_cyanrip_args(args) is not None


def test_a_rip_is_still_refused_after_the_exemption_was_added() -> None:
    """Would this have failed before the change? No — which is the point. It
    exists so a later widening of FILE_ONLY_FLAGS cannot quietly reopen the hole
    the whole sanitiser was written to close."""
    refusal = script_mod.sanitise_cyanrip_args(["-d", "/dev/sr0", "-o", "flac"])
    assert refusal is not None and "-N" in refusal


# --- preflight: say it before the disc pass, not forty minutes in ------------


def _preflight_for(text: str) -> list[str]:
    from platterpus.uiscript.runner import _preflight

    return _preflight(script_mod.parse(text))


def test_preflight_names_every_step_that_will_be_refused() -> None:
    """The whole point: the operator learns before step 1, not on the drive."""
    problems = _preflight_for(
        "log start\n"
        "cyanrip --version\n"
        "cyanrip -d /dev/sr0 -o flac\n"
        "cyanrip -N -d /dev/sr0 -t 1\n"
    )
    assert len(problems) == 2, problems
    assert any("L3" in p and "-N" in p for p in problems)
    assert any("L4" in p and "=" in p for p in problems)


def test_preflight_is_silent_on_a_clean_script() -> None:
    """The floor, from the other side. A preflight that reported something for
    every script would be noise, and noise at the top of a transcript is scrolled
    past — which is the same as not being there."""
    assert _preflight_for("cyanrip --version\ncyanrip -N -d /dev/sr0 -x") == []


def test_preflight_reruns_the_real_sanitiser_rather_than_describing_it() -> None:
    """A second description of what is refused would drift from the guard the
    first time either changed, and the copy the operator reads is the one that
    would be wrong. Asserted structurally because the alternative — a comment
    claiming they agree — is the shape this project keeps paying for."""
    import inspect

    from platterpus.uiscript.runner import _preflight

    src = inspect.getsource(_preflight)
    assert "sanitise_cyanrip_args(" in src


def test_preflight_does_not_filter_the_run() -> None:
    """It moves the *notice* earlier, nothing else. Dropping the refused steps
    would lose their per-step failure rows, and a transcript that never mentions
    a step is indistinguishable from a script that never contained it."""
    steps = script_mod.parse("cyanrip -d /dev/sr0 -o flac\nlog after\n")
    from platterpus.uiscript.runner import _preflight

    assert len(_preflight(steps)) == 1
    assert len(steps) == 2, "preflight must not consume steps"


def test_the_transcript_puts_the_preflight_above_the_steps() -> None:
    """Below the step list it would be read after the thing it was meant to
    prevent."""
    report = RunReport(
        started_at="2026-08-12T00:00:00+00:00",
        app_version="test",
        preflight=["L3: cyanrip -d /dev/sr0 — refused: no -N"],
    )
    report.steps.append(StepRecord(3, "cyanrip -d /dev/sr0", Outcome.FAIL, "refused"))
    text = report_mod.render(report)
    # Wording widened 2026-08-24: the preflight now also names verbs with no
    # handler, which are not "refused" so much as unable to run.
    assert "cannot run" in text
    assert text.index("L3: cyanrip -d /dev/sr0 — refused: no -N") < text.index(
        "[ FAIL "
    )


def test_the_preflight_survives_into_the_json() -> None:
    """The transcript is pasted; the JSON is what a machine reads. A finding in
    only one of them is a finding half the consumers cannot see."""
    report = RunReport(started_at="t", app_version="v", preflight=["L1: nope"])
    assert report.as_dict()["preflight"] == ["L1: nope"]


# --- the three defects the 2026-08-12 rig run found --------------------------


def test_wait_for_rip_fails_when_no_rip_is_running() -> None:
    """A wait that succeeds by finding nothing is the shape the script's own
    header forbids.

    On the rig, `rip` had just failed — the Start button was disabled because
    the disc never identified — and `wait-for-rip 7200` then reported **ok
    immediately**, in SECTION D, in a transcript whose entire purpose was
    proving the rip happened.
    """
    from platterpus.uiscript.report import Outcome
    from platterpus.uiscript.runner import ScriptRunner

    class _NoRip:
        _rip_worker = None

    runner = ScriptRunner.__new__(ScriptRunner)
    runner._window = _NoRip()
    recorded: list[tuple[Outcome, str]] = []
    runner._record = lambda step, outcome, detail="": recorded.append((outcome, detail))  # type: ignore[method-assign]
    runner._arm_deadline = lambda *a, **k: recorded.append((Outcome.PASS, "ARMED"))  # type: ignore[method-assign]

    runner._do_wait_for_rip(script_mod.parse("wait-for-rip 7200")[0])
    assert recorded and recorded[0][0] is Outcome.FAIL, recorded
    assert "nothing to wait for" in recorded[0][1]
    assert not any(d == "ARMED" for _o, d in recorded), "it armed a deadline anyway"


def test_a_refused_cyanrip_step_invalidates_the_last_result() -> None:
    """The stale-subject bug, found by the fork reading their own transcript.

    Four times in one rig run, `expect-cyanrip` / `expect-exit` graded the
    *previous* invocation because the step between them was refused and never
    ran. L316's *"expected exit 1, got 0"* was testing C5's `-f` probe, not the
    C6 line it followed. **Had `-f` exited 1, that assertion would have passed
    for a command that never ran.**
    """
    import ast
    import inspect
    import textwrap

    from platterpus.uiscript.runner import ScriptRunner

    # THE BACKSTOP, structural: the clear is the first thing the handler DOES
    # (imports aside), so an early return added later cannot skip it. The first
    # version of this test read one refusal branch's source, and a refusal added
    # on 2026-09-24 returned without clearing while it stayed green (TASKS D7).
    # The behaviour, every refusal path through the real `_execute`, is
    # `test_no_refused_cyanrip_step_leaves_the_previous_result_to_be_graded`.
    tree = ast.parse(textwrap.dedent(inspect.getsource(ScriptRunner._do_cyanrip)))
    body = [
        node
        for node in tree.body[0].body  # type: ignore[attr-defined]
        if not isinstance(node, ast.Import | ast.ImportFrom)
        and not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))
    ]
    first = body[0]
    assert (
        isinstance(first, ast.Expr)
        and isinstance(first.value, ast.Call)
        and isinstance(first.value.func, ast.Attribute)
        and first.value.func.attr == "_forget_last_cyanrip_result"
    ), ast.dump(first)


def test_expect_exit_reports_no_subject_rather_than_a_stale_one() -> None:
    """The other half: clearing the state is only useful if the assertions then
    say so. Asserted through the real handler, not by reading it."""
    from platterpus.uiscript.report import Outcome
    from platterpus.uiscript.runner import ScriptRunner

    runner = ScriptRunner.__new__(ScriptRunner)
    runner._last_cyanrip_argv = []
    runner._last_cyanrip_output = ""
    runner._last_cyanrip_exit = None
    recorded: list[tuple[Outcome, str]] = []
    runner._record = lambda step, outcome, detail="": recorded.append((outcome, detail))  # type: ignore[method-assign]

    runner._do_expect_exit(script_mod.parse("expect-exit 1")[0])
    assert recorded[0][0] is Outcome.ERROR
    assert "no cyanrip command has run" in recorded[0][1]


def test_expect_cyanrip_can_match_a_string_containing_quotes() -> None:
    """cyanrip prints `Missing "=" in track metadata "1"`. Until the raw tail
    existed there was no spelling of that assertion the language could carry —
    the quotes were consumed as grouping characters before the comparison, so
    the fork's C3 had to settle for a weakened substring and reported it as a
    gap in the language rather than in their test. It was."""
    step = script_mod.parse('expect-cyanrip Missing "=" in track metadata')[0]
    assert step.raw_tail == 'Missing "=" in track metadata'
    # The lossy form is what it used to match on, and it could never have hit.
    assert step.joined() == "Missing = in track metadata"
    assert step.joined() not in 'Missing "=" in track metadata'


def test_the_raw_tail_strips_the_verb_and_the_comment_and_nothing_else() -> None:
    """A floor on the new field: it must not smuggle the verb back in, and it
    must still respect the comment rule that a `#` inside quotes is data."""
    assert script_mod.parse("log  hello   there  ")[0].raw_tail == "hello   there"
    assert script_mod.parse("log hi # trailing")[0].raw_tail == "hi"
    assert (
        script_mod.parse('album "Greatest Hits #2"')[0].raw_tail == '"Greatest Hits #2"'
    )


def test_the_pin_role_phrase_never_claims_an_open_round_between_rounds() -> None:
    """The message an operator reads at 2am must not tell them a falsehood.

    `expect-ripper-under-test` said *"the build the open handshake round is
    reviewing"* unconditionally. On 2026-08-27 round 14 had **closed** — the pin
    under review had become the approved production pin — and an operator who had
    just installed the fork's *newer* release read a sentence implying they were
    behind when they were ahead. The run aborted correctly in two seconds; what
    misdirected was the explanation.

    Both branches asserted, because a phrase that is right in one state and silent
    about the other is the same defect with better odds.
    """
    from platterpus.deps import fork_source
    from platterpus.uiscript.runner import _pin_role_phrase

    phrase = _pin_role_phrase()
    closed = fork_source.same_commit(fork_source.PIN_UNDER_REVIEW, fork_source.FORK_PIN)
    if closed:
        # The glossary's word since R261 (2026-12-04): "approved build". This branch
        # first ran at round 44's close (2026-12-07), when the pin under review
        # became the approved build, and caught the old wording here.
        assert "APPROVED build" in phrase, phrase
        assert "open" not in phrase.replace("no handshake round is open", ""), (
            f"claims a round is open while the pin equals the production pin: {phrase}"
        )
    else:
        assert (
            f"handshake round {fork_source.PIN_UNDER_REVIEW_ROUND} reviews" in phrase
        ), phrase
        assert "open" not in phrase.casefold(), phrase
    assert fork_source.PIN_UNDER_REVIEW in phrase, (
        f"the phrase must name the pin it is talking about: {phrase}"
    )


def test_the_wrong_ripper_failure_names_a_command_not_a_gui_path() -> None:
    """`CLAUDE.md`: a procedure handed back in prose is work handed back.

    The failure pointed at *"Settings -> the ripper beta channel, then take the
    offer"* when a single pasteable command exists. An operator at 2am with a disc
    in the drive should get the command.
    """
    import inspect

    from platterpus.uiscript import runner as runner_mod

    src = inspect.getsource(runner_mod.ScriptRunner._do_expect_ripper_under_test)
    # **Comments stripped before matching.** The first version of this assertion
    # failed on the comment that *documents* the old wording — a test tripped by
    # prose about its own subject, which is the same "satisfied by the wrong thing"
    # shape read backwards. What matters is the string the operator sees.
    code = "\n".join(
        line for line in src.splitlines() if not line.lstrip().startswith("#")
    )
    assert "--install-ripper" in code, (
        "the failure must name the one-command remedy, not a menu path"
    )
    assert "the ripper beta channel" not in code, (
        "the GUI-path remedy is still in the message — an operator who can paste a "
        "command should be given a command"
    )


class TestNothingToSend:
    """**A run that touched no drive must not pack an archive or ask for a folder.**

    2026-09-08: an acceptance run aborted at section A four seconds in — wrong
    ripper installed — and still built a multi-hundred-megabyte archive (the app
    log dominates it) and put up a modal offering to open the folder. Three
    attempts produced three archives and three dialogs. The maintainer's report:
    *"it keeps asking me to open a folder and makes a new compressed file"*.

    **The asymmetry is the whole design.** Suppressing an archive that HAD
    evidence costs an overnight disc pass; skipping one nothing needed costs a
    dialog. So the predicate answers True only when it is certain there is
    nothing, and every doubtful case builds the archive.
    """

    @staticmethod
    def _report(*steps: tuple[str, Outcome]) -> RunReport:
        report = RunReport(started_at="s", app_version="v")
        report.steps = [
            StepRecord(line_no=n, source=src, outcome=out)
            for n, (src, out) in enumerate(steps, start=1)
        ]
        return report

    def test_a_precondition_abort_has_nothing_to_send(self) -> None:
        """The real shape: 14 executed, 223 skipped, no disc touched."""
        report = self._report(
            ("cyanrip --version", Outcome.PASS),
            ("expect-ripper-under-test", Outcome.FAIL),
            ("abort-if-failed the installed ripper is wrong", Outcome.PASS),
            # PREVENTED — the abort stopped them; they wanted to run and could
            # not. Named SKIPPED until round 18; the docstring above ("223
            # skipped") describes this state under the old word.
            ("rip", Outcome.BLOCKED),
            ("screenshot afterfullrip", Outcome.BLOCKED),
            ("rig-check", Outcome.BLOCKED),
        )
        assert report.produced_no_artifacts()

    def test_an_EXECUTED_rip_always_has_something_to_send(self) -> None:
        """The direction that must never be wrong. A rip ran; the archive is the
        deliverable of the night and suppressing it would lose a disc pass."""
        report = self._report(
            ("cyanrip --version", Outcome.PASS),
            ("rip", Outcome.PASS),
            ("expect-rip-complete", Outcome.FAIL),
        )
        assert not report.produced_no_artifacts()

    def test_a_screenshot_or_a_rig_check_alone_is_enough(self) -> None:
        """Each artifact verb counts on its own — a loop that only looked for
        `rip` would drop a run whose only output is images or a manifest."""
        for verb in ("screenshot shot1", "rig-check"):
            report = self._report(
                ("cyanrip --version", Outcome.PASS), (verb, Outcome.PASS)
            )
            assert not report.produced_no_artifacts(), verb

    def test_a_disc_census_that_read_the_drive_has_something_to_send(self) -> None:
        """The owner's census of 2026-12-04 on 0.7.133 (TASKS R266): 18 of 18
        passed, no rip, and the app said it "stopped before it touched the drive"
        and made no archive. A `cyanrip` step that names the device, or any
        `record-*` step, is evidence on its own."""
        census = self._report(
            ("cyanrip --version", Outcome.PASS),
            (
                "cyanrip -N -d (device) -I --read-vendor-settings (consumer) "
                "(diagnostics)",
                Outcome.PASS,
            ),
        )
        assert not census.produced_no_artifacts()
        for verb in ("record-drive-speed census", "record-kernel-log census"):
            report = self._report(
                ("cyanrip --version", Outcome.PASS), (verb, Outcome.INFO)
            )
            assert not report.produced_no_artifacts(), verb
        # The floor in the other direction: `--version` touches no disc.
        assert self._report(("cyanrip --version", Outcome.PASS)).produced_no_artifacts()

    def test_a_FAILED_rip_still_counts(self) -> None:
        """A rip that failed part-way is exactly when the evidence matters most.
        Only SKIPPED means it never ran."""
        report = self._report(("rip", Outcome.FAIL))
        assert not report.produced_no_artifacts()

    def test_an_empty_run_has_nothing_to_send(self) -> None:
        """Nothing executed, so nothing was produced. Stated because the first
        version of the docstring claimed the opposite of what the code did."""
        assert RunReport(started_at="s", app_version="v").produced_no_artifacts()

    def test_snapshot_is_deliberately_not_an_artifact_verb(self) -> None:
        """The non-triviality floor. `snapshot` renders into the transcript and
        writes no file; counting it would make every real run look artifact-rich
        and this predicate would never once answer True."""
        assert "snapshot" not in RunReport.ARTIFACT_VERBS
        report = self._report(("snapshot atstart", Outcome.PASS))
        assert report.produced_no_artifacts()


@pytest.mark.parametrize(
    "refused",
    [
        "cyanrip -N -d /dev/sr0 -t 1",  # the sanitiser's refusal (round 8's case)
        "cyanrip -N -s (offset) -l 1",  # (offset) with no set-drive-offset (2026-09-24)
        'cyanrip -N -d "/dev/sr0',  # a line that does not parse
        "cyanrip",  # arity: nothing to run
    ],
    ids=["sanitiser", "offset-unexpandable", "parse-error", "arity"],
)
def test_no_refused_cyanrip_step_leaves_the_previous_result_to_be_graded(
    refused: str,
) -> None:
    """TASKS row D7: the fork's round-8 list still names "a refused command leaves
    the previous result live". Re-checked this session, it had come back: the
    `(offset)` refusal and a malformed line returned without clearing, so the next
    `expect-exit` graded the command before them. Driven through the real
    `_execute`, with a real previous invocation that the assertions would PASS
    against if it were still live."""
    from test_uiscript_drive_offset import _Window

    from platterpus.uiscript.report import Outcome, RunReport
    from platterpus.uiscript.runner import ScriptRunner

    runner = ScriptRunner(_Window())  # type: ignore[arg-type]
    runner._report = RunReport(started_at="t", app_version="test")
    runner._last_cyanrip_argv = ["cyanrip", "-N", "-f", "-d", "/dev/sr0"]
    runner._last_cyanrip_exit = 1
    runner._last_cyanrip_output = 'Missing "=" in track metadata "1"'
    for step in script_mod.parse(
        f'{refused}\nexpect-exit 1\nexpect-cyanrip Missing "=" in track metadata'
    ):
        runner._execute(step)
    first, *graded = runner._report.steps
    assert first.outcome in (Outcome.FAIL, Outcome.ERROR), first
    # NON-TRIVIALITY: two assertions ran, and each would have PASSED against the
    # stale invocation seeded above.
    assert len(graded) == 2
    for record in graded:
        assert record.outcome is Outcome.ERROR, record
        assert "no cyanrip command has run" in record.detail, record.detail
