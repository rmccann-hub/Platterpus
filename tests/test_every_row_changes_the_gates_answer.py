"""Every row of the shared table changes the gate's answer, watched and not claimed.

**Why this file exists.** ``tests/test_handshake_conformance.py`` has a test named for
each row of ``docs/handshake-protocol.md`` §8, and a named test is a claim. Our round 47
lap 4 S14 told the fork that ten rows had gone unread by our gate until 2026-12-24. They
asked the harder question of their own gate, *does the row's case, fed to the gate,
change its answer*, and found five rows claimed by tests that never asked it; their round
48 lap 1 S3 says the same could hold of our other forty. It did, of the tests: measured
2026-12-27, nine of our rows asked only a helper, and about twenty saw the gate say one
thing, so each would have passed on a gate that always said it.

So each row here is a PAIR fed to ``round_status``, what ``--status`` and the pin switch
read: a round that closes, and the same round with the row's one difference. The answer
has to change, and the refusal has to say why in words that name the row's subject, or a
round could be refused for a reason the row is not about.

The laps declare the protocol this gate implements, so every row binds. Rows whose
answer is not a round's state (C13a, C14, C19, C20) are fed to ``--release-gate``.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Final

import pytest

_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
_PIN: Final[str] = "5bc654d"
_OURS_REPO: Final[str] = "https://github.com/rmccann-hub/Platterpus"
_FORK_REPO: Final[str] = "https://github.com/rmccann-hub/cyanrip"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "handshake_rows", _ROOT / "scripts" / "handshake.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


#: One lap: its fields in order. A value of ``None`` leaves the field out.
Fields = dict[str, str | None]


@dataclass
class World:
    """A round's laps before they are written, by lap number, odd ones the fork's."""

    round: int = 60
    laps: dict[int, Fields] = field(default_factory=dict)
    #: What rewrites a lap's header once it is written out.
    lines: dict[int, Callable[[str], str]] = field(default_factory=dict)
    #: The laps whose declared digest covers these laps, not every earlier one.
    digest_over: dict[int, tuple[int, ...]] = field(default_factory=dict)
    #: A lap filed under another name, or filed as another round.
    names: dict[int, str] = field(default_factory=dict)


def _ours(lap: int) -> bool:
    return lap % 2 == 0


def _lap(hs: ModuleType, number: int, lap: int, verdict: str, peer: str) -> Fields:
    """A complete lap of today's shape. ``peer`` is the other side's newest verdict."""
    ours = _ours(lap)
    source = (
        "none — no lap of the peer's exists yet"
        if lap == 1
        else f"round-{number:02d}-lap-{lap - 1:02d}.md at "
        f"{'cyanrip' if ours else 'platterpus'}@abc1234"
    )
    return {
        "HANDSHAKE-PROTOCOL": str(hs.PROTOCOL_VERSION),
        "HANDSHAKE-ROUND": str(number),
        "HANDSHAKE-LAP": str(lap),
        "HANDSHAKE-FROM": "platterpus" if ours else "cyanrip-fork",
        "HANDSHAKE-VERDICT": verdict,
        "HANDSHAKE-APP-VERSION": "platterpus 0.6.4",
        "HANDSHAKE-RIPPER-VERSION": (
            "cyanrip 0.9.4-rc1+platterpus.4 (platterpus-fork-g5bc654d)"
        ),
        "HANDSHAKE-PIN": _PIN,
        "HANDSHAKE-PEER-VERDICT": peer,
        "HANDSHAKE-PEER-VERDICT-SOURCE": source,
        "HANDSHAKE-OUR-VERSION": "platterpus/0.6.4",
        "HANDSHAKE-OUR-PIN": "abc1234",
        "HANDSHAKE-PEER-VERSION": "0.9.4-rc1+platterpus.4",
        "HANDSHAKE-PEER-PIN": _PIN,
        "HANDSHAKE-READY-TO-READ": "yes — released by the operator",
        "HANDSHAKE-FROM-REPO": _OURS_REPO if ours else _FORK_REPO,
        "HANDSHAKE-FROM-COMMIT": "def5678",
        "HANDSHAKE-TO-REPO": _FORK_REPO if ours else _OURS_REPO,
        "HANDSHAKE-TO-VERSION": "cyanrip 0.9.4-rc1+platterpus.4",
        "HANDSHAKE-INBOUND-HELD": "none",
        "HANDSHAKE-INBOUND-OBSERVED": "none",
        "HANDSHAKE-AGREED-CHANGES": "none",
        "HANDSHAKE-NEXT-LAP": f"{lap + 1} (yours): your reading; the round closes on it",
        "HANDSHAKE-TESTED": (
            "T1-T8 and T14 on the pair above — the full suite green under CI's import "
            "path, with PYTEST_EXIT read from pytest's own status. NOT tested: any drive."
        ),
    }


def _closing(hs: ModuleType, number: int = 60) -> World:
    """Their lap 1 ``OPEN``, our lap 2 ``GO``, their lap 3 ``GO``: a round that closes."""
    return World(
        round=number,
        laps={
            1: _lap(hs, number, 1, "OPEN", "OPEN"),
            2: _lap(hs, number, 2, "GO", "OPEN"),
            3: _lap(hs, number, 3, "GO", "GO"),
        },
    )


def _path(root: Path, world: World, lap: int) -> Path:
    name = world.names.get(lap, f"round-{world.round:02d}-lap-{lap:02d}.md")
    return root / ("outbound" if _ours(lap) else "inbound") / name


def _text(world: World, lap: int, digest: str | None) -> str:
    header: Fields = {**world.laps[lap], "HANDSHAKE-ROUND-DIGEST": digest}
    body = "\n".join(f"{k}: {v}" for k, v in header.items() if v is not None)
    edit = world.lines.get(lap)
    return f"{edit(body) if edit is not None else body}\n\nlap {lap} body\n"


def _write(hs: ModuleType, root: Path, world: World) -> None:
    """Write the laps in order, each declaring the digest of the laps before it."""
    for folder in ("outbound", "inbound", "verified"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    digests = hs._round_digest()
    for lap in sorted(world.laps):
        path = _path(root, world, lap)
        over = world.digest_over.get(lap, tuple(n for n in world.laps if n < lap))
        if lap in over:
            # A digest over exact bytes cannot cover the file carrying it (C35), so
            # the one case that tries hashes the lap as it stood without the line.
            path.write_text(_text(world, lap, None), encoding="utf-8")
        held = [_path(root, world, n) for n in over]
        rows = [digests._row_for(p) for p in held if p.is_file()]
        value = digests.digest_of(rows) if rows else "01ba4719c80b6fe9"
        declared = f"sha256/16 = {value} over {len(rows)} lap(s)"
        path.write_text(_text(world, lap, declared), encoding="utf-8")


def _answer(hs: ModuleType, root: Path, world: World) -> tuple[str, str]:
    """``(state, everything the gate said)`` for the round."""
    _write(hs, root, world)
    lines = hs.round_status(root)
    rows = [ln for ln in lines if ln.startswith(f"round-{world.round}: ")]
    assert len(rows) == 1, lines
    return rows[0].rsplit(" ", 1)[-1], "\n".join(lines)


# --- the two edits most rows need ----------------------------------------------------

Edit = Callable[[ModuleType, World], None]


def _set(lap: int, name: str, value: str | None) -> Edit:
    def edit(_hs: ModuleType, world: World) -> None:
        assert name in world.laps[lap], name
        world.laps[lap][name] = value

    return edit


def _set_after(lap: int, name: str) -> Edit:
    """Take out a field an earlier edit of the same row added."""

    def edit(_hs: ModuleType, world: World) -> None:
        assert world.laps[lap].pop(name, None) is not None, name

    return edit


def _add(lap: int, **values: str) -> Edit:
    def edit(_hs: ModuleType, world: World) -> None:
        for name, value in values.items():
            world.laps[lap]["HANDSHAKE-" + name.replace("_", "-")] = value

    return edit


def _both(*edits: Edit) -> Edit:
    def edit(hs: ModuleType, world: World) -> None:
        for one in edits:
            one(hs, world)

    return edit


def _none(_hs: ModuleType, _world: World) -> None:
    """The round as it stands, which closes."""


def _line(lap: int, was: str, now: str) -> Edit:
    """Rewrite one line of a lap's header, which has to be there once."""

    def edit(_hs: ModuleType, world: World) -> None:
        def rewrite(body: str) -> str:
            assert re.findall(f"(?m)^{re.escape(was)}$", body) == [was], was
            return re.sub(f"(?m)^{re.escape(was)}$", lambda _m: now, body)

        world.lines[lap] = rewrite

    return edit


def _digest(lap: int, *over: int) -> Edit:
    def edit(_hs: ModuleType, world: World) -> None:
        world.digest_over[lap] = over

    return edit


def _drop(lap: int) -> Edit:
    def edit(_hs: ModuleType, world: World) -> None:
        del world.laps[lap]

    return edit


def _protocol(lap: int, step: int) -> Edit:
    """The lap declares ``step`` above (or below) what this gate implements."""

    def edit(hs: ModuleType, world: World) -> None:
        world.laps[lap]["HANDSHAKE-PROTOCOL"] = str(hs.PROTOCOL_VERSION + step)

    return edit


def _file_as(lap: int, name: str) -> Edit:
    def edit(_hs: ModuleType, world: World) -> None:
        world.names[lap] = name

    return edit


def _five_laps(fourth: str) -> Edit:
    """Theirs ``OPEN``, ours ``GO``, theirs ``OPEN``, ours ``fourth``, theirs ``GO``."""

    def edit(hs: ModuleType, world: World) -> None:
        n = world.round
        world.laps = {
            1: _lap(hs, n, 1, "OPEN", "OPEN"),
            2: _lap(hs, n, 2, "GO", "OPEN"),
            3: _lap(hs, n, 3, "OPEN", "GO"),
            4: _lap(hs, n, 4, fourth, "OPEN"),
            5: _lap(hs, n, 5, "GO", fourth),
        }

    return edit


def _we_close(transcribed: str) -> Edit:
    """Theirs ``OPEN``, ours ``OPEN``, theirs ``GO``, ours ``GO`` naming their lap 3."""

    def edit(hs: ModuleType, world: World) -> None:
        n = world.round
        world.laps = {
            1: _lap(hs, n, 1, "OPEN", "OPEN"),
            2: _lap(hs, n, 2, "OPEN", "OPEN"),
            3: _lap(hs, n, 3, "GO", "OPEN"),
            4: _lap(hs, n, 4, "GO", transcribed),
        }

    return edit


def _past_the_limit(hs: ModuleType, world: World) -> None:
    """The close arrives in laps 22 and 23."""
    n = world.round
    world.laps = {
        1: _lap(hs, n, 1, "OPEN", "OPEN"),
        22: _lap(hs, n, 22, "GO", "OPEN"),
        23: _lap(hs, n, 23, "GO", "GO"),
    }
    world.laps[22]["HANDSHAKE-PEER-VERDICT-SOURCE"] = (
        f"round-{n}-lap-01.md at cyanrip@abc1234"
    )


_LIMIT: Final[dict[str, str]] = {
    "OVERRIDE": "§6a-bis R7, the lap limit",
    "OVERRIDE_BY": "the operator, 2026-12-27",
    "OVERRIDE_WHY": "the last two laps carry only the close",
}


def _withdrawn(lap: int, reason: str | None) -> Edit:
    edits = [_set(lap, "HANDSHAKE-VERDICT", "WITHDRAWN")]
    if reason is not None:
        edits.append(_add(lap, WITHDRAWN_REASON=reason))
    return _both(*edits)


_TAKEN_BACK: Final[str] = "the build under test was withdrawn by its operator"


@dataclass(frozen=True)
class Row:
    """One case: the round that closes, the row's difference, and the refusal's words."""

    row: str
    allowed: Edit
    refused: Edit
    #: Words the refusal has to carry, so it is refused for THIS reason.
    says: tuple[str, ...]
    #: The refused round's state.
    state: str = "OPEN"
    #: The round's number, where the row is about one.
    allowed_round: int = 60
    #: Whose closing lap is the wrong one, for the failure's name.
    side: str = ""
    #: Words the CLOSING answer has to carry, for a row about what a close prints.
    prints: tuple[str, ...] = ()


def _either(row: str, wrong: Callable[[int], Edit], *says: str) -> tuple[Row, Row]:
    """A row about one closing lap, asked of ours (lap 2) and of theirs (lap 3).

    A gate reads its own side's lap and the peer's by different code, so a row that
    holds for one says nothing of the other.
    """
    return (
        Row(row, _none, wrong(2), (*says, "round-60-lap-02.md"), side="ours"),
        Row(row, _none, wrong(3), (*says, "round-60-lap-03.md"), side="theirs"),
    )


def _without(name: str) -> Callable[[int], Edit]:
    return lambda lap: _set(lap, f"HANDSHAKE-{name}", None)


def _verdict_line(now: str) -> Callable[[int], Edit]:
    return lambda lap: _line(lap, "HANDSHAKE-VERDICT: GO", now)


def _overriding(**values: str) -> Callable[[int], Edit]:
    return lambda lap: _add(lap, **values)


_GO: Final[str] = "HANDSHAKE-VERDICT: GO"
_RECORDED: Final[Edit] = _both(_past_the_limit, _add(22, **_LIMIT), _add(23, **_LIMIT))

ROWS: Final[tuple[Row, ...]] = (
    Row("C1", _none, _both(_drop(1), _drop(3)), ("they-verified=NO",)),
    *_either("C2", lambda lap: _set(lap, "HANDSHAKE-VERDICT", "HOLD"), "HOLD"),
    *_either("C3", _without("PEER-PIN"), "HANDSHAKE-PEER-PIN"),
    *_either("C4", _without("TESTED"), "HANDSHAKE-TESTED"),
    *_either("C5", _without("VERDICT"), "HANDSHAKE-VERDICT"),
    *_either("C6", _verdict_line(f"{_GO}\nHANDSHAKE-VERDICT: HOLD"), "more than once"),
    *_either("C7", _verdict_line(f"    {_GO}"), "HANDSHAKE-VERDICT"),
    *_either("C8", _verdict_line(f"```\n{_GO}\n```"), "HANDSHAKE-VERDICT"),
    *_either("C9", _without("APP-VERSION"), "HANDSHAKE-APP-VERSION"),
    Row(
        "C10",
        _set(2, "HANDSHAKE-APP-VERSION", None),
        _set(2, "HANDSHAKE-APP-VERSION", None),
        ("HANDSHAKE-APP-VERSION",),
        allowed_round=7,
    ),
    *_either("C11", lambda lap: _set(lap, "HANDSHAKE-VERDICT", "GOOD"), "GOOD"),
    *_either("C12", lambda lap: _set(lap, "HANDSHAKE-ROUND", "61"), "61"),
    Row("C13", _five_laps("GO"), _five_laps("HOLD"), ("HOLD",)),
    *_either("C15", lambda lap: _protocol(lap, 1), "refusing rather than guessing"),
    Row("C16", _none, _set(3, "HANDSHAKE-VERDICT", "OPEN"), ("OPEN — not closed",)),
    *_either(
        "C17",
        lambda lap: _both(
            _set(lap, "HANDSHAKE-VERDICT", "HOLD"), _add(lap, TEST_PIN="abc1234")
        ),
        "HOLD",
    ),
    Row(
        "C18",
        _both(_add(2, TEST_PIN="abc1234"), _add(3, TEST_PIN="abc1234")),
        _both(_add(2, TEST_PIN=_PIN), _set(2, "HANDSHAKE-PIN", None)),
        ("HANDSHAKE-PIN",),
    ),
    Row("C21", _none, _digest(3, 2), ("RECONCILE",)),
    Row("C22", _none, _digest(3, 2), ("RECONCILE", "over 1,", "over 2:")),
    *_either("C23", _without("INBOUND-HELD"), "HANDSHAKE-INBOUND-HELD"),
    Row(
        "C24",
        _both(
            _set(2, "HANDSHAKE-INBOUND-HELD", "none"),
            _set(3, "HANDSHAKE-INBOUND-HELD", "none"),
        ),
        _set(2, "HANDSHAKE-INBOUND-HELD", None),
        ("HANDSHAKE-INBOUND-HELD",),
    ),
    *_either("C25", _without("FROM-COMMIT"), "HANDSHAKE-FROM-COMMIT"),
    *_either(
        "C26",
        lambda lap: _set(lap, "HANDSHAKE-TO-REPO", "https://github.com/someone/else"),
        "someone/else",
    ),
    Row(
        "C27",
        _none,
        _withdrawn(3, _TAKEN_BACK),
        ("§4b withdrawn", _TAKEN_BACK),
        state="WITHDRAWN",
    ),
    *_either("C28", lambda lap: _withdrawn(lap, None), "HANDSHAKE-WITHDRAWN-REASON"),
    *_either("C29", lambda lap: _protocol(lap, -1), "C29"),
    Row("C30", _RECORDED, _past_the_limit, ("21", "C30")),
    Row(
        "C31",
        _RECORDED,
        _both(_RECORDED, _set_after(22, "HANDSHAKE-OVERRIDE-WHY")),
        ("HANDSHAKE-OVERRIDE-WHY", "C31"),
    ),
    Row(
        "C33",
        _none,
        _both(
            _digest(3, 2),
            _add(
                3,
                OVERRIDE="§5a, the digest rule",
                OVERRIDE_BY=_LIMIT["OVERRIDE_BY"],
                OVERRIDE_WHY="the two records agree in every way that matters",
            ),
        ),
        ("not overridable", "C33"),
    ),
    Row("C35", _none, _digest(3, 1, 2, 3), ("RECONCILE",)),
    Row("C36", _none, _digest(3, 1), ("RECONCILE",)),
    Row(
        "C37",
        _none,
        _file_as(3, "round-60-lap-03-notes.md"),
        ("resolved from inbound/round-60-lap-01.md is OPEN",),
    ),
    Row(
        "C38",
        _none,
        _set(3, "HANDSHAKE-READY-TO-READ", "no"),
        ("round-60-lap-03.md", "C38"),
    ),
    Row("C39", _we_close("GO"), _we_close("HOLD"), ("HOLD", "round-60-lap-03.md")),
    Row(
        "C40",
        _none,
        _set(3, "HANDSHAKE-VERDICT", "HOLD"),
        ("HOLD", "C40"),
        prints=("OPEN from lap 1", "round-60-lap-03.md declaring GO"),
    ),
    *_either("C41", _without("PEER-VERDICT"), "HANDSHAKE-PEER-VERDICT"),
    Row(
        "C42",
        _none,
        _drop(3),
        ("round-60-lap-01.md (OPEN) (row C42)",),
        prints=("round-60-lap-03.md (GO) (row C42)",),
    ),
    Row("C43", _protocol(1, 0), _protocol(1, 1), ("round-60-lap-01.md",)),
    *_either("C44", _without("AGREED-CHANGES"), "HANDSHAKE-AGREED-CHANGES"),
    Row(
        "C45",
        _set(
            2, "HANDSHAKE-AGREED-CHANGES", "read it in our parser | ours | not landed"
        ),
        _set(2, "HANDSHAKE-AGREED-CHANGES", None),
        ("HANDSHAKE-AGREED-CHANGES",),
    ),
    *_either(
        "C46",
        lambda lap: _set(lap, "HANDSHAKE-NEXT-LAP", "4: your reading"),
        "HANDSHAKE-NEXT-LAP",
    ),
    *_either("C47", _without("INBOUND-OBSERVED"), "HANDSHAKE-INBOUND-OBSERVED"),
    *_either("C48", _verdict_line(f"~~~\n{_GO}\n~~~"), "HANDSHAKE-VERDICT"),
    *_either("C49", _verdict_line(f"```\n{_GO}"), "HANDSHAKE-VERDICT"),
    Row("C50", _none, _set(3, "HANDSHAKE-PEER-VERDICT", "HOLD"), ("HOLD",)),
    Row("C52", _none, _set(3, "HANDSHAKE-PIN", "abc1234"), ("abc1234", _PIN)),
    *_either(
        "C53",
        lambda lap: _set(lap, "HANDSHAKE-PIN", "the build under test"),
        "HANDSHAKE-PIN",
    ),
    *_either(
        "C54",
        lambda lap: _set(lap, "HANDSHAKE-PEER-VERDICT-SOURCE", "your closing file"),
        "your closing file",
    ),
)


#: Rows whose answer is not a round's state: each has its own test below.
_ASKED_BELOW: Final[frozenset[str]] = frozenset(
    {"C13a", "C14", "C19", "C20", "C32", "C34", "C51"}
)


def test_every_binding_row_is_asked_here() -> None:
    """A row the shared table grows, and this file lacks, fails here."""
    text = (_ROOT / "docs" / "handshake-protocol.md").read_text(encoding="utf-8")
    table = set(re.findall(r"^\|\s*(C\d+[a-z]?)\s*\|", text, re.MULTILINE))
    assert len(table) >= 55, "the table's shape changed, and this no longer reads it"
    asked = {row.row for row in ROWS} | _ASKED_BELOW
    assert table == asked, sorted(table ^ asked)


def test_each_rows_case_changes_the_gates_answer(tmp_path: Path) -> None:
    """The round closes; with the row's one difference it does not, and it says why."""
    hs = _load()
    wrong: list[str] = []
    for index, row in enumerate(ROWS):
        name = f"{row.row} {row.side}".strip()
        answers = []
        for which, edit, number in (
            ("allowed", row.allowed, row.allowed_round),
            ("refused", row.refused, 60),
        ):
            world = _closing(hs, number)
            edit(hs, world)
            answers.append(_answer(hs, tmp_path / f"{index}{which}", world))
        (allowed, allowed_said), (refused, refused_said) = answers
        if allowed != "CLOSED":
            wrong.append(f"{name}: the control did not close:\n{allowed_said}")
        if refused != row.state:
            wrong.append(f"{name}: read {refused}, not {row.state}:\n{refused_said}")
        missing = [w for w in row.says if w not in refused_said]
        missing += [w for w in row.prints if w not in allowed_said]
        if missing:
            wrong.append(f"{name}: not said: {missing}\n{refused_said}")
    assert len(ROWS) >= 72, "the list of cases shrank"
    assert not wrong, "\n\n".join(wrong)


def _after_the_close(hs: ModuleType, root: Path, verdict: str) -> tuple[str, str]:
    """The closed round with our lap 4 declaring ``verdict`` after it."""
    world = _closing(hs)
    world.laps[4] = _lap(hs, 60, 4, verdict, "GO")
    return _answer(hs, root, world)


def test_C13a_a_later_lap_is_refused_only_when_it_says_something_else(
    tmp_path: Path,
) -> None:
    hs = _load()
    state, said = _after_the_close(hs, tmp_path / "same", "GO")
    assert state == "CLOSED" and "illegal transition" not in said, said
    state, said = _after_the_close(hs, tmp_path / "other", "HOLD")
    assert state == "CLOSED" and "illegal transition refused: round-60" in said, said


def test_C14_C19_C20_the_release_gate_names_what_is_open(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """From v8 neither kind of release waits on a round (C19, C20), so what the open
    round changes is what the gate SAYS; and an empty record is never a close (C14)."""
    hs = _load()
    closed, opened, empty = (tmp_path / name for name in ("closed", "opened", "empty"))
    _write(hs, closed, _closing(hs))
    world = _closing(hs)
    _drop(3)(hs, world)
    _write(hs, opened, world)
    empty.mkdir()
    for kind in ([], ["--prerelease"]):
        said = {}
        for root in (closed, opened, empty):
            code = hs.main(["--release-gate", *kind, "--handshake-dir", str(root)])
            assert code == 0, (kind, root.name)
            heard = capsys.readouterr()
            said[root.name] = heard.out + heard.err
        assert "every round is closed" in said["closed"], (kind, said)
        assert "round-60: " in said["opened"] and "round OPEN" in said["opened"], said
        assert "no handshake rounds recorded" in said["empty"], (kind, said)
        assert "every round is closed" not in said["opened"] + said["empty"], said
    assert hs.main(["--status", "--handshake-dir", str(closed)]) == 0
    assert hs.main(["--status", "--handshake-dir", str(opened)]) == 1
    assert hs.main(["--status", "--handshake-dir", str(empty)]) == 1


def test_C32_an_override_is_honoured_and_printed_with_the_state(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Honoured: the round past the limit closes with it, and stays open without it.
    Printed: with its rule, who and why while the round is open, counted by round once
    it is finished, and every time the state is."""
    hs = _load()
    words = (_LIMIT["OVERRIDE"], _LIMIT["OVERRIDE_BY"], _LIMIT["OVERRIDE_WHY"])
    still_open = _both(_RECORDED, _set(23, "HANDSHAKE-VERDICT", "HOLD"))
    for name, edit, code, said_of_it in (
        ("closed", _RECORDED, 0, ("recorded in finished round(s) 60",)),
        ("open", still_open, 1, words),
        ("without", _past_the_limit, 1, ()),
    ):
        world = _closing(hs)
        edit(hs, world)
        _write(hs, tmp_path / name, world)
        for _time in range(2):
            status = ["--status", "--handshake-dir", str(tmp_path / name)]
            assert hs.main(status) == code, name
            said = capsys.readouterr().out
            assert all(word in said for word in said_of_it), (name, said)
            assert said_of_it or not any(word in said for word in words), said


def test_C34_a_file_declaring_its_lap_twice_is_not_hashed(tmp_path: Path) -> None:
    """Asked of what the gate calls at a close: the container changes no digest, and
    the same file declaring one lap does."""
    hs = _load()
    world = _closing(hs)
    _write(hs, tmp_path, world)
    closing = _path(tmp_path, world, 3)
    stray = tmp_path / "inbound" / "round-60-lap-02.md"
    header = "HANDSHAKE-ROUND: 60\nHANDSHAKE-FROM: cyanrip-fork\nHANDSHAKE-LAP: 2\n"
    for twice in (True, False):
        stray.write_text(header + ("HANDSHAKE-LAP: 10\n" if twice else ""), "utf-8")
        record = sorted(tmp_path.glob("*/round-60-*.md"))
        assert stray in record and len(record) == 4
        answer = hs.digest_blocker(closing, record)
        assert (answer is None) is twice, (twice, answer)


def test_C51_a_source_that_names_no_lap_is_said_and_not_refused_by_step_five(
    tmp_path: Path,
) -> None:
    """Step 5 refuses a wrong transcription of our verdict (C50) and only prints that
    it could not check one whose source names no lap of ours (C51).

    Our gate still leaves this round OPEN, for its own reason: it reads their lap as a
    closing file too, and one whose source cannot be placed cannot be audited. The
    fork's gate closed it, which their round 48 lap 1 S3 invited us to look for; our
    lap 2 of that round asked for one answer in the shared text, which is v15's row
    C54. So C51 is what a lap declaring 14 is told, and one declaring 15 is refused,
    each said once: both sides' readings find it.
    """
    hs = _load()
    world = _closing(hs)
    _set(3, "HANDSHAKE-PEER-VERDICT-SOURCE", "your closing file")(hs, world)
    _state, said = _answer(hs, tmp_path / "v15", world)
    assert said.count("row C54") == 1 and "row C51" not in said, said
    world = _closing(hs)
    for lap in world.laps.values():
        lap["HANDSHAKE-PROTOCOL"] = "14"
    _set(3, "HANDSHAKE-PEER-VERDICT-SOURCE", "your closing file")(hs, world)
    _state, said = _answer(hs, tmp_path / "unplaced", world)
    assert "was not checked" in said and "row C51" in said, said
    assert "row C50" not in said, said
    world = _closing(hs)
    _set(3, "HANDSHAKE-PEER-VERDICT", "HOLD")(hs, world)
    _state, said = _answer(hs, tmp_path / "wrong", world)
    assert "was not checked" not in said and "HOLD" in said, said
