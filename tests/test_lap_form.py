"""A lap is in the one form both sides share, read from the shared text (TASKS R463).

The owner, 2026-12-27: *"both sides to to align on lap/round testing, formatting,
language, etc."* The fork wrote the form down as `lap-format.md` in round 48 lap 5, and
`scripts/lap_form.py` is our own reading of it. The good lap here is that same lap, as
sent: it was written with the fork's checker and not with ours, so the two readings are
held to each other, and each fault below is one line of it changed.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from typing import Final

import pytest

_REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO_ROOT / "scripts"))

import lap_form  # noqa: E402

_HANDSHAKE: Final[Path] = _REPO_ROOT / "docs" / "handshake"
_LAP: Final[str] = (_HANDSHAKE / "inbound" / "round-48-lap-05.md").read_text("utf-8")
#: The form as the fork's round 48 lap 5 S9 proposes it, and `seam-rules.md` v13 with
#: the one paragraph our lap 6 adds to S-21.
_DRAFTS: Final[dict[str, str]] = {
    "lap-format.md": "ac5c627a938ed3f05c21f62585605c9d65b62827823d38cbbf663e2b39146cf5",
    "seam-rules.md": "79fe6003994a72e611fe091a7571a779d3b3841ca75e3d0e50da31987f0216d2",
}
_STANDING: Final[str] = "Where everything stands: "


def _format() -> lap_form.LapFormat:
    form = lap_form.the_format()
    assert form is not None
    return form


def _problems(text: str) -> list[str]:
    return lap_form.form_problems(text, _format(), "lap")


def _one(text: str) -> str:
    """The single problem of a lap with one thing changed in it."""
    assert text != _LAP, "the change was not made"
    (problem,) = _problems(text)
    return problem


def _without(section: str) -> str:
    """The good lap without one section, heading and all."""
    before, _heading, rest = _LAP.partition(f"## {section}\n")
    assert rest, section
    return f"{before}## {rest.partition('## ')[2]}"


def test_the_drafts_are_the_ones_the_two_sides_named_byte_for_byte() -> None:
    """A shared file is the same on both sides or it is not shared."""
    folder = _HANDSHAKE / "draft-shared-v15"
    held = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in folder.iterdir()
    }
    assert held == _DRAFTS


def test_everything_the_text_lists_is_read_from_it() -> None:
    form = _format()
    assert len(form.fields) == 42 and len(form.sections) == 16
    assert (len(form.keys), len(form.summary), form.words) == (8, 7, 200)
    assert form.parties[0] == "us" and "GitHub" in form.parties
    assert len(form.checks) == 16 and form.checks[0] == "every-item"


def test_every_rule_of_when_a_thing_is_due_is_one_the_check_knows() -> None:
    """`_due` lets a rule it does not know pass, so a new one must fail here."""
    form = _format()
    known = ("always", "from lap 2", "the opener's laps", "as needed")
    known += ("a lap that declares", "when a rule")
    said = {when for _name, when in (*form.fields, *form.sections)}
    assert [when for when in said if not when.startswith(known)] == []


@pytest.mark.parametrize("text", ["", "| Field | When |\n| a | always |\n", "words"])
def test_a_text_that_cannot_be_read_whole_passes_no_lap(text: str) -> None:
    """Read as an empty form it would ask for nothing, and every lap would pass."""
    assert lap_form.read_format(text) is None
    (problem,) = lap_form.form_problems(_LAP, None, "lap")
    assert "could not be read" in problem


@pytest.mark.parametrize("heading", ["| Field | When |", "| Heading | When |"])
def test_a_table_of_the_text_that_is_gone_is_noticed(heading: str) -> None:
    path = _HANDSHAKE / "draft-shared-v15" / "lap-format.md"
    text = path.read_text(encoding="utf-8")
    assert heading in text and lap_form.read_format(text) is not None
    assert lap_form.read_format(text.replace(heading, "| Other | x |")) is None


def test_the_lap_the_fork_sent_in_this_form_passes_our_reading_of_it() -> None:
    """The control: theirs was checked by their tool, and ours agrees with it."""
    assert _problems(_LAP) == []


def test_a_lap_from_before_the_form_does_not() -> None:
    """The other control, on a real lap: ours of the day before."""
    text = (_HANDSHAKE / "outbound" / "round-48-lap-04.md").read_text("utf-8")
    problems = _problems(text)
    assert any(f"{_STANDING}New" in p for p in problems)
    assert any(f"{_STANDING}Enforced" in p for p in problems)


def test_a_lap_with_no_body_is_refused_and_does_not_raise() -> None:
    for text in ("", "HANDSHAKE-LAP: 6\n", "LSL: 4\n", "\x00\n## \n"):
        assert _problems(text)


# ─── The header ───


def _line(field: str) -> str:
    (line,) = [x for x in _LAP.splitlines() if x.startswith(f"{field}: ")]
    return line


def test_a_field_left_out_is_named_whichever_it_is() -> None:
    form = _format()
    asked = [name for name, when in form.fields if when in ("always", "from lap 2")]
    assert len(asked) >= 35
    for name in asked:
        # The mark that ends the header is asked for by its own sentence.
        wanted = "no `LSL:` line" if name == "LSL" else f"{name} is not declared"
        assert wanted in _one(_LAP.replace(f"{_line(name)}\n", "", 1)), name


def test_a_first_lap_owes_no_field_about_an_earlier_one() -> None:
    first = _LAP.replace(_line("HANDSHAKE-LAP"), "HANDSHAKE-LAP: 1", 1)
    first = first.replace(f"{_line('HANDSHAKE-PEER-PIN')}\n", "", 1)
    assert _problems(first) == []


def test_the_side_that_opened_the_round_says_so_in_each_of_its_laps() -> None:
    line = f"{_line('HANDSHAKE-OPENER')}\n"
    unsaid = _LAP.replace(line, "", 1)
    assert "HANDSHAKE-OPENER is not declared" in _one(unsaid)
    lap = _line("HANDSHAKE-LAP")
    assert _problems(unsaid.replace(lap, "HANDSHAKE-LAP: 6", 1)) == []


def test_two_fields_the_wrong_way_round_are_refused() -> None:
    one, other = _line("HANDSHAKE-FROM"), _line("HANDSHAKE-TO")
    swapped = _LAP.replace(f"{one}\n{other}\n", f"{other}\n{one}\n", 1)
    assert "HANDSHAKE-TO stands where the format has HANDSHAKE-FROM" in _one(swapped)


def test_a_field_declared_twice_is_refused() -> None:
    line = _line("HANDSHAKE-VERDICT")
    twice = _LAP.replace(f"{line}\n", f"{line}\n{line}\n", 1)
    assert "HANDSHAKE-VERDICT is declared 2 times" in _one(twice)


def test_an_override_is_declared_whole_or_not_at_all() -> None:
    """The lap here has one; most laps have none."""
    by = f"{_line('HANDSHAKE-OVERRIDE-BY')}\n"
    why = f"{_line('HANDSHAKE-OVERRIDE-WHY')}\n"
    part = _LAP.replace(f"{by}{why}", "", 1)
    assert "without HANDSHAKE-OVERRIDE-BY, HANDSHAKE-OVERRIDE-WHY" in _one(part)
    none = part.replace(f"{_line('HANDSHAKE-OVERRIDE')}\n", "", 1)
    assert none != part and _problems(none) == []


# ─── The sections ───


@pytest.mark.parametrize(
    "section",
    [
        "What this lap carries",
        "Confirmations",
        "Corrections",
        "Where everything stands: Landmarks",
        "Where everything stands: Closed",
        "Where everything stands: New",
        "Where everything stands: Pending",
        "Where everything stands: Open",
        "Where everything stands: Documents",
        "Where everything stands: Enforced",
        "Questions",
        "Explicitly not asking",
        "The run and the close",
        "Diagnostics",
    ],
)
def test_each_section_is_there_with_something_under_it(section: str) -> None:
    problems = _problems(_without(section))
    assert any(f"no '## {section}' with a statement" in p for p in problems)
    emptied = _LAP.replace(f"## {section}\n", f"## {section}\n\n## Another\n", 1)
    problems = _problems(emptied)
    assert any(f"no '## {section}' with a statement" in p for p in problems)


def test_the_sections_above_are_all_the_text_asks_of_every_reply() -> None:
    due = [n for n, when in _format().sections if when in ("always", "from lap 2")]
    assert len(due) == 14


def test_a_heading_may_go_on_after_a_colon_and_not_otherwise() -> None:
    longer = _LAP.replace("## Corrections\n", "## Corrections: our lap 3\n", 1)
    assert _problems(longer) == []
    other = _LAP.replace("## Corrections\n", "## Corrections and more\n", 1)
    assert any("no '## Corrections'" in p for p in _problems(other))


def test_sections_out_of_order_are_refused() -> None:
    swapped = _LAP.replace("## Questions\n", "## Hold\n", 1)
    swapped = swapped.replace("## Explicitly not asking\n", "## Questions\n", 1)
    swapped = swapped.replace("## Hold\n", "## Explicitly not asking\n", 1)
    problems = _problems(swapped)
    assert any(
        "among its sections, Explicitly not asking stands" in p for p in problems
    )


def test_a_section_that_stands_twice_is_refused() -> None:
    again = _LAP.replace(
        "## Diagnostics\n", "## Questions\n\nS98 NOTE: none.\n\n## Diagnostics\n", 1
    )
    assert any("'## Questions' stands 2 times" in p for p in _problems(again))


@pytest.mark.parametrize(
    "before", ["## What this lap carries\n", "## Questions\n", "## Diagnostics\n"]
)
def test_a_subject_of_the_laps_own_stands_in_the_one_place_for_them(
    before: str,
) -> None:
    subject = "## Something else\n\nS98 NOTE: This.\n\n"
    problems = _problems(_LAP.replace(before, f"{subject}{before}", 1))
    assert any("'## Something else' is a subject" in p for p in problems)
    placed = _LAP.replace("## Corrections\n", f"{subject}## Corrections\n", 1)
    assert _problems(placed) == []


def test_nothing_comes_after_diagnostics() -> None:
    more = f"{_LAP}\n## One more thing\n\nS98 NOTE: This.\n"
    assert any("does not end with '## Diagnostics'" in p for p in _problems(more))


@pytest.mark.parametrize("number", [1, 2, 3, 4, 5, 6, 7, 8])
def test_each_diagnostics_line_is_there_and_in_its_place(number: int) -> None:
    key = _format().keys[number - 1]
    (line,) = [x for x in _LAP.splitlines() if f" NOTE: {key}: " in x]
    for broken in ("", line.replace(key, "D9 Other")):
        problem = _one(_LAP.replace(line, broken, 1))
        assert "D1 Instructions" in problem and "D8 Questions" in problem


def test_a_lap_that_says_go_ends_with_the_summary_and_all_seven_headings() -> None:
    line = _line("HANDSHAKE-VERDICT")
    go = _LAP.replace(line, "HANDSHAKE-VERDICT: GO", 1)
    assert "it says GO" in _one(go)
    headings = [f"## {name}\n\nS98 NOTE: This.\n\n" for name in _format().summary]
    end = "## Diagnostics\n"
    whole = f"## Round summary\n\n{''.join(headings)}{end}"
    assert _problems(go.replace(end, whole, 1)) == []
    for heading in headings:
        part = go.replace(end, whole.replace(heading, ""), 1)
        assert any("it says GO" in p for p in _problems(part)), heading


def test_the_short_reading_lap_of_the_protocol_keeps_its_own_headings() -> None:
    """Protocol 14 §6d: *The run*, *Close conditions* and *Verdict* in place of one."""
    said = "".join(
        f"## {name}\n\nS98 NOTE: This.\n\n"
        for name in ("The run", "Close conditions", "Verdict")
    )
    short = _without("The run and the close")
    assert any("no '## The run and the close'" in p for p in _problems(short))
    short = short.replace("## Corrections\n", f"{said}## Corrections\n", 1)
    assert _problems(short) == []


# ─── What the statements say ───


def test_every_ask_is_named_under_questions_and_a_range_names_what_is_in_it() -> None:
    asks = [
        s.number for s in lap_form.statements_in(_LAP.splitlines()) if s.kind == "ASK"
    ]
    assert len(asks) >= 5
    questions = _LAP.partition("## Questions\n")[2].partition("## ")[0]
    for said, passes in (
        ("The asks are S9, S10, S36, S38 and S41.", True),
        ("The asks are S9 to S41.", True),
        ("The asks are S9, S10, S36 and S38.", False),
        ("The asks are S9, S10, S36, S38 and your S41.", False),
    ):
        changed = _LAP.replace(questions, f"\nS99 NOTE: {said}\n\n", 1)
        assert (_problems(changed) == []) is passes, said


def test_a_statement_has_no_more_words_than_the_text_allows() -> None:
    form = _format()
    subject = "## Corrections\n"
    for extra, passes in ((0, True), (1, False)):
        long = " ".join(["word"] * (form.words + extra))
        added = _LAP.replace(subject, f"{subject}\nS98 NOTE: {long}\n", 1)
        assert (_problems(added) == []) is passes
