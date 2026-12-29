"""T15 — the shared protocol's conformance table, run against our gate.

**Why this file exists.** `PROTOCOL.md` §8 is a 14-row table of cases a conforming
gate must refuse (and one it must allow). Both projects are meant to have a test
per row; the fork's are in their `tests/release_gate.py`. This is ours, one test
per row, in the table's order, so a row-by-row comparison between the two
implementations is possible without reading either one's prose.

**Their framing, and it is the reason this is "still first":** a close means
nothing while the two gates read the record differently. One side can believe a
round is closed while the other believes it is open — the exact failure both gates
exist to prevent.

**The last row matters as much as the others.** A gate that can never say yes is a
wall, not a gate, and it passes every refusal test in the table. That row is
asserted here for that reason and not for completeness.

Each test names its row so a divergence report can cite it. Where our behaviour
differs from the table, the test says so explicitly rather than being deleted or
weakened — a skipped conformance row is a divergence nobody can see.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SCRIPT = _REPO_ROOT / "scripts" / "handshake.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("handshake_conf", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def hs() -> ModuleType:
    return _load()


def _header(**overrides: str | None) -> str:
    """A complete, closing header. Pass ``None`` to omit a field.

    Built from the required-field lists rather than typed out, so adding a
    required field cannot leave this positive control quietly incomplete.
    """
    fields: dict[str, str | None] = {
        "HANDSHAKE-PROTOCOL": "2",
        "HANDSHAKE-ROUND": "9",
        "HANDSHAKE-LAP": "2",
        "HANDSHAKE-FROM": "platterpus",
        "HANDSHAKE-VERDICT": "GO",
        "HANDSHAKE-APP-VERSION": "platterpus 0.6.4",
        "HANDSHAKE-RIPPER-VERSION": (
            "cyanrip 0.9.4-rc1+platterpus.4 (platterpus-fork-g5bc654d)"
        ),
        "HANDSHAKE-PIN": "5bc654d",
        "HANDSHAKE-PEER-VERDICT": "GO",
        "HANDSHAKE-OUR-VERSION": "platterpus/0.6.4",
        "HANDSHAKE-OUR-PIN": "abc1234",
        "HANDSHAKE-PEER-VERSION": "0.9.4-rc1+platterpus.4",
        "HANDSHAKE-PEER-PIN": "5bc654d",
        # RELEASED, because this helper's contract is "a COMPLETE closing header"
        # and from round 19 a lap that does not declare its release state cannot
        # close (2026-09-14). Added when `test_C19_a_stable_release_is_allowed_...`
        # went red: its fixture is `round-99`, so the grandfather does not cover it
        # and the gate correctly refused a stand-in that declared nothing.
        #
        # **That is the floor working, not a false failure.** C19 is the half that
        # asserts the gate can still say YES — a gate that can only refuse is a wall
        # — so the one test guaranteed to catch an over-broad release rule is the one
        # that caught it. Teaching the stand-in to declare is the fix; exempting
        # fixtures from the rule would have made every other test here assert against
        # a world the product does not have (`CLAUDE.md`: *what does my stand-in do
        # that the real thing does not?*).
        "HANDSHAKE-READY-TO-READ": "yes — released by the operator on 2026-09-14",
        # WHAT THE LAP HOLDS, AND THE LEDGER (2026-09-25). Every real lap from round 9
        # on carries INBOUND-HELD (row C23), and every one since round 22 the other
        # two; the stand-in carried none of them, which was invisible while the gate
        # read none of them. Once it did, this stand-in stopped closing — the gate was
        # right and the stand-in was more permissive than the record it stands for.
        # WHO IT IS FROM AND TO (row C25), read by the gate since 2026-12-24. Every real
        # lap since round 19 carries the four; the addressee follows the sender (C26).
        "HANDSHAKE-FROM-REPO": "https://github.com/rmccann-hub/Platterpus",
        "HANDSHAKE-FROM-COMMIT": "def5678",
        "HANDSHAKE-TO-REPO": "https://github.com/rmccann-hub/cyanrip",
        "HANDSHAKE-TO-VERSION": "cyanrip 0.9.4-rc1+platterpus.4",
        "HANDSHAKE-INBOUND-HELD": "none",
        "HANDSHAKE-INBOUND-OBSERVED": "none",
        "HANDSHAKE-AGREED-CHANGES": "none",
        # Long enough to clear the evidence floor. It read 'T1-T8 and T14 on the pair above' — 31 characters
        # naming nothing in particular — and the close/status tests leaned on that
        # passing. `evidence_blockers` (2026-08-18) refuses content-free evidence, so
        # this went red: the gate was correct and the STAND-IN WAS MORE PERMISSIVE THAN
        # THE PRODUCT. CLAUDE.md, "what does my stand-in do that the real thing does
        # not?" — the answer here was "accept a close with no evidence".
        "HANDSHAKE-TESTED": (
            "T1-T8 and T14 on the pair above — the full suite green under CI's import path, with "
            "PYTEST_EXIT read from pytest's own status. NOT tested: any drive."
        ),
    }
    fields.update(overrides)
    # Row C26: a lap from the fork is addressed to us, unless the test says otherwise.
    if (
        fields.get("HANDSHAKE-FROM") == "cyanrip-fork"
        and "HANDSHAKE-TO-REPO" not in overrides
    ):
        fields["HANDSHAKE-FROM-REPO"], fields["HANDSHAKE-TO-REPO"] = (
            fields["HANDSHAKE-TO-REPO"],
            fields["HANDSHAKE-FROM-REPO"],
        )
    return "\n".join(f"{k}: {v}" for k, v in fields.items() if v is not None) + "\n"


# --- row 14 first, because every other row passes on a gate that always refuses --


def test_C16_a_complete_two_sided_tested_round_is_ALLOWED(hs: ModuleType) -> None:
    """*"complete two-sided tested round → allow — a gate that can never say yes
    is a wall, not a gate."*

    Asserted before the refusals on purpose: it is the row that makes the other
    thirteen mean something.
    """
    assert hs.wire_verdict(_header()) == "GO"
    assert hs.close_blockers(_header()) == [], hs.close_blockers(_header())
    assert hs.protocol_refusal(_header()) is None


# --- rows 1-13, the refusals, in the table's order ----------------------------


def test_C1_our_go_with_no_peer_verdict_refuses_naming_it(hs: ModuleType) -> None:
    """*"our `GO`, no peer verdict → refuse, naming the missing peer verdict."*"""
    blockers = hs.close_blockers(_header(**{"HANDSHAKE-PEER-VERDICT": None}))
    assert blockers, "a GO with no peer verdict closed the round"
    assert any("HANDSHAKE-PEER-VERDICT" in b for b in blockers), blockers


def test_C2_our_go_with_peer_hold_refuses_naming_the_peer_verdict(
    hs: ModuleType,
) -> None:
    """*"our `GO`, peer `HOLD` → refuse, naming the peer verdict."*

    The case that used to close on our side: we read our own verdict only.
    """
    blockers = hs.close_blockers(_header(**{"HANDSHAKE-PEER-VERDICT": "HOLD"}))
    assert any("peer verdict" in b and "HOLD" in b for b in blockers), blockers


@pytest.mark.parametrize(
    "field",
    [
        "HANDSHAKE-OUR-VERSION",
        "HANDSHAKE-OUR-PIN",
        "HANDSHAKE-PEER-VERSION",
        "HANDSHAKE-PEER-PIN",
    ],
)
def test_C3_both_go_any_close_field_missing_refuses_naming_it(
    hs: ModuleType, field: str
) -> None:
    """*"both `GO`, any identity field missing → refuse, naming the field."*

    Swept over all four rather than spot-checked on one: a gate enforcing three of
    four would look identical from the outside.
    """
    blockers = hs.close_blockers(_header(**{field: None}))
    assert any(field in b for b in blockers), blockers


def test_C4_both_go_without_tested_refuses(hs: ModuleType) -> None:
    """*"both `GO`, no `HANDSHAKE-TESTED` → refuse."*

    The maintainer's *"proper testing is needed"*, as a field: a round that closed
    with nothing tested is a release nobody checked.
    """
    blockers = hs.close_blockers(_header(**{"HANDSHAKE-TESTED": None}))
    assert any("HANDSHAKE-TESTED" in b for b in blockers), blockers


def test_C5_a_verdict_field_absent_entirely_refuses(hs: ModuleType) -> None:
    """*"verdict field absent entirely → refuse."* Fails closed, never permissive."""
    text = _header(**{"HANDSHAKE-VERDICT": None})
    assert hs.wire_verdict(text) is None
    assert hs.close_blockers(text), "an absent verdict closed the round"


def test_C6_a_verdict_declared_twice_refuses_as_ambiguous(hs: ModuleType) -> None:
    """*"verdict declared twice → refuse as ambiguous."*

    Not the first, not the last. Both values are present and the file's author
    meant one of them; guessing which is a guess wearing a derivation's clothes.
    """
    text = _header() + "HANDSHAKE-VERDICT: HOLD\n"
    assert hs.wire_fields(text)["HANDSHAKE-VERDICT"] == hs.AMBIGUOUS
    assert hs.wire_verdict(text) != "GO"
    assert any("more than once" in b for b in hs.close_blockers(text))
    # And the reverse order must behave identically — a parser taking the last
    # value would pass one of these and fail the other.
    reversed_text = "HANDSHAKE-VERDICT: HOLD\n" + _header()
    assert hs.wire_verdict(reversed_text) != "GO"


def test_C7_an_indented_or_prose_verdict_does_not_match(hs: ModuleType) -> None:
    """*"verdict indented / inside prose → refuse; the declaration did not match."*"""
    assert hs.wire_verdict("  HANDSHAKE-VERDICT: GO\n") is None
    assert hs.wire_verdict("> HANDSHAKE-VERDICT: GO\n") is None
    assert hs.wire_verdict("this is not a closing GO, we are holding\n") is None


def test_C8_a_close_illustrated_inside_a_fence_is_not_a_close(hs: ModuleType) -> None:
    """*"a complete close illustrated inside a ``` block → refuse, and do not adopt
    any of the illustrated values."*

    **The row that was found the hard way, on our file, by their gate.** They read
    the example block in our lap-3 §1 and compiled an illustrated
    `HANDSHAKE-PEER-VERSION` into their binary as a fact about us. Ours had the
    same hole, and it did not fire only because the illustrated verdict happened
    to match the real one — and our suite asserted the wrong behaviour outright.
    """
    illustrated = (
        "HANDSHAKE-PROTOCOL: 2\n"
        "HANDSHAKE-ROUND: 9\n"
        "HANDSHAKE-LAP: 2\n"
        "HANDSHAKE-FROM: platterpus\n"
        "HANDSHAKE-VERDICT: HOLD\n"
        "HANDSHAKE-APP-VERSION: platterpus 0.6.4\n"
        "HANDSHAKE-RIPPER-VERSION: cyanrip 0.9.4-rc1 (platterpus-fork-gabc1234)\n"
        "HANDSHAKE-PIN: abc1234\n"
        "\n# What a close looks like\n\n"
        "```\n" + _header() + "```\n"
    )
    # The real declaration wins and the illustrated one is invisible.
    assert hs.wire_verdict(illustrated) == "HOLD"
    fields = hs.wire_fields(illustrated)
    for adopted in hs.REQUIRED_CLOSE_FIELDS:
        assert adopted not in fields, (
            f"{adopted} was adopted from an illustrated example — this is the "
            "defect that put a fabricated fact about us into their binary"
        )
    # Tilde fences too, and an info string on the fence.
    assert "HANDSHAKE-TESTED" not in hs.wire_fields("~~~text\n" + _header() + "~~~\n")
    assert "HANDSHAKE-TESTED" not in hs.wire_fields("```md\n" + _header() + "```\n")


def test_C11_an_unrecognised_verdict_refuses(hs: ModuleType) -> None:
    """*"unrecognised verdict → refuse."* Not agreement, and not an error to skip."""
    for value in ("MAYBE", "APPROVED", "yes", "Go", ""):
        text = _header(**{"HANDSHAKE-VERDICT": value or "  "})
        assert hs.wire_verdict(text) != "GO", value
        assert hs.close_blockers(text), value


def test_C12_a_declared_round_that_differs_from_its_file_refuses(
    hs: ModuleType, tmp_path: Path
) -> None:
    """*"declared round ≠ the round it is filed under → refuse."*"""
    path = tmp_path / "round-9.md"
    path.write_text(_header(**{"HANDSHAKE-ROUND": "8"}), encoding="utf-8")
    problems = hs.check_wire_header(path)
    assert any("HANDSHAKE-ROUND: 8" in p and "round 9" in p for p in problems), problems


def test_C13_a_later_hold_after_a_go_that_did_NOT_close_governs(
    hs: ModuleType, tmp_path: Path
) -> None:
    """*"a later lap declaring `HOLD` after an earlier lap's `GO`, where that `GO` did
    **not** close the round (no peer verdict, missing fields) → refuse — the round was
    never closed, and the latest lap governs."*

    **This test used to build the OTHER case** — a complete close followed by a HOLD,
    asserted to reopen the round — which is C13a's, with the opposite answer since
    v3. It passed because our gate still implemented v2's reopen, so it pinned the
    divergence as if it were the row. The fork found the same mislabel in their own
    suite on 2026-09-23 (``cyanrip@3ad160f:tests/release_gate.py:191-192``, *"Until
    2026-09-23 the test claiming C13 built the OTHER case"*); ours survived two days
    longer.
    """
    root = _v5_world(
        hs,
        tmp_path / "hs",
        [
            # Their opener, OPEN: no peer GO exists, so our GO below cannot close.
            (
                "inbound",
                1,
                {"HANDSHAKE-VERDICT": "OPEN", "HANDSHAKE-PEER-VERDICT": "OPEN"},
            ),
            (
                "outbound",
                2,
                {
                    "HANDSHAKE-PEER-VERDICT": "OPEN",
                    hs.PEER_VERDICT_SOURCE_FIELD: "round-99-lap-01.md at cyanrip@abc1234",
                },
            ),
        ],
    )
    assert _state(hs.round_status(root)) == "OPEN", "the GO must not have closed"
    (root / "outbound" / "round-99-lap-03.md").write_text(
        _v5_lap(hs, "platterpus", 3, **{"HANDSHAKE-VERDICT": "HOLD"}), encoding="utf-8"
    )
    lines = hs.round_status(root)
    assert _state(lines) == "OPEN", lines
    assert "yes (HOLD — not closed)" in lines[0], "the latest lap must govern"
    assert not [ln for ln in lines if ln.startswith(hs.ILLEGAL_TRANSITION_PREFIX)], (
        "nothing closed, so nothing after it is a transition"
    )


def _closed_then(
    hs: ModuleType, root: Path, direction: str, **later: str | None
) -> Path:
    """A round that CLOSES at lap 3, then a lap 4 from ``direction`` with ``later``."""
    _we_spoke_first_and_they_closed(hs, root)
    assert _state(hs.round_status(root)) == "CLOSED", "the positive control"
    sender = "cyanrip-fork" if direction == "inbound" else "platterpus"
    (root / direction / "round-99-lap-04.md").write_text(
        _v5_lap(hs, sender, 4, **later), encoding="utf-8"
    )
    return root


@pytest.mark.parametrize("direction", ["outbound", "inbound"])
@pytest.mark.parametrize("verdict", ["HOLD", "OPEN"])
def test_C13a_a_different_verdict_after_a_close_is_refused_and_the_round_stays_CLOSED(
    hs: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    direction: str,
    verdict: str,
) -> None:
    """C13a — *"a later lap after the round reached a terminal state, declaring a
    verdict other than the one that made it terminal → refuse the file as an
    illegal transition; the round stays in its terminal state."*

    Either side, because §4a's transitions belong to the round, not to a party.
    """
    root = _closed_then(
        hs, tmp_path / "hs", direction, **{"HANDSHAKE-VERDICT": verdict}
    )
    lines = hs.round_status(root)
    assert _state(lines) == "CLOSED", lines
    refused = [ln for ln in lines if ln.startswith(hs.ILLEGAL_TRANSITION_PREFIX)]
    assert len(refused) == 1, lines
    assert f"{direction}/round-99-lap-04.md declares {verdict}" in refused[0], refused
    assert "closed at lap 3" in refused[0] and "row C13a" in refused[0], refused
    assert any(
        ln.startswith(hs.TERMINAL_NOTE_PREFIX + "round-99 reached CLOSED at lap 3")
        for ln in lines
    ), lines
    # THE EFFECT. `--status` fails closed while no later round exists: the objection
    # has nowhere else to live yet. Under v7 the release gate refused too; under v8 a
    # round can no more hold a release than authorise one (§16), so the release gate
    # permits and PRINTS the refusal, which is the half that can still fail.
    assert hs.illegal_transition_blockers(lines) == refused
    assert hs.main(["--status", "--handshake-dir", str(root)]) == 1
    capsys.readouterr()
    assert hs.main(["--release-gate", "--handshake-dir", str(root)]) == 0
    assert "row C13a" in capsys.readouterr().err


def test_C13a_a_later_lap_declaring_the_SAME_verdict_is_not_a_transition(
    hs: ModuleType, tmp_path: Path
) -> None:
    """*"A later lap declaring the same verdict is not a transition"* — v6's
    amendment. Under §5b the second side's closing lap follows the close on the first
    side's gate; C13a as v3–v5 wrote it refused that lap, and replaying our own
    record lap by lap finds ten such laps in eight rounds (10, 14, 15, 16, 22, 23, 24,
    26), every one declaring GO. So this is the case the record is made of."""
    root = _closed_then(hs, tmp_path / "hs", "outbound")  # lap 4 declares GO
    lines = hs.round_status(root)
    assert _state(lines) == "CLOSED", lines
    assert not [ln for ln in lines if ln.startswith(hs.ILLEGAL_TRANSITION_PREFIX)], (
        lines
    )
    assert hs.main(["--release-gate", "--handshake-dir", str(root)]) == 0


def test_C13a_a_later_lap_its_operator_has_not_released_is_not_a_transition(
    hs: ModuleType, tmp_path: Path
) -> None:
    """A held lap is a draft (§4a, K1: *"a lap is sent when it is released"*), so it
    proposes nothing. Under v2's reopen this held lap turned a closed round OPEN,
    because the newest lap was read and a held lap reads as no verdict."""
    root = _closed_then(
        hs,
        tmp_path / "hs",
        "inbound",
        **{"HANDSHAKE-VERDICT": "HOLD", "HANDSHAKE-READY-TO-READ": "no — held"},
    )
    lines = hs.round_status(root)
    assert _state(lines) == "CLOSED", lines
    assert not [ln for ln in lines if ln.startswith(hs.ILLEGAL_TRANSITION_PREFIX)], (
        lines
    )


def test_C13a_a_later_round_takes_the_objection_and_releases_the_hold(
    hs: ModuleType, tmp_path: Path
) -> None:
    """Our reading of the release effect, and the half that stops it being a wall.

    The refused lap is sent and can never be edited, so a hold with no way out would
    block every future release. Once a later round exists the objection has
    somewhere to live — *"new evidence opens a new round"* — and that round's own
    state governs. The refusal is still printed: it is history, not a hold.
    """
    root = _closed_then(hs, tmp_path / "hs", "inbound", **{"HANDSHAKE-VERDICT": "HOLD"})
    (root / "inbound" / "round-100-lap-01.md").write_text(
        _v5_lap(
            hs,
            "cyanrip-fork",
            1,
            **{
                "HANDSHAKE-ROUND": "100",
                "HANDSHAKE-VERDICT": "OPEN",
                "HANDSHAKE-PEER-VERDICT": "OPEN",
            },
        ),
        encoding="utf-8",
    )
    lines = hs.round_status(root)
    assert [ln for ln in lines if ln.startswith(hs.ILLEGAL_TRANSITION_PREFIX)], lines
    assert hs.illegal_transition_blockers(lines) == []
    assert any(ln.startswith("round-100:") and ln.endswith("OPEN") for ln in lines)


def test_C13a_never_outranks_C43(hs: ModuleType, tmp_path: Path) -> None:
    """A file after the close that declares a protocol above ours: the ROUND is
    refused (C43), and a closed earlier lap must not rescue it. Fail-closed ordering:
    a round we cannot grade is not a round we may call terminal."""
    root = _closed_then(
        hs,
        tmp_path / "hs",
        "inbound",
        **{"HANDSHAKE-PROTOCOL": str(hs.PROTOCOL_VERSION + 1)},
    )
    lines = hs.round_status(root)
    assert _state(lines) == "OPEN", lines
    assert any("refused inbound/round-99-lap-04.md" in ln for ln in lines), lines


def test_C14_no_round_files_at_all_refuses(hs: ModuleType, tmp_path: Path) -> None:
    """*"no round files at all → refuse; an empty record is not agreement."*"""
    lines = hs.round_status(tmp_path)
    assert lines and "no handshake rounds" in lines[0], lines
    # And through the gate itself, which is the surface that matters.
    import pytest as _pytest

    # Since protocol v8 the release gate does not refuse (§6b, E1), so the surface
    # that refuses an empty record is `--status`, which decides whether a round is
    # closed and so whether the pin may move. The release gate must still NAME it.
    monkey = _pytest.MonkeyPatch()
    try:
        monkey.setattr(hs, "HANDSHAKE_DIR", tmp_path)
        assert hs.main(["--status"]) == 1
        assert hs.main(["--release-gate"]) == 0
    finally:
        monkey.undo()


def test_C15_a_higher_protocol_version_refuses_rather_than_guessing(
    hs: ModuleType,
) -> None:
    """*"`HANDSHAKE-PROTOCOL` higher than implemented → refuse rather than guess."*

    A gate reading a file one version ahead cannot know which of that version's
    rules it is silently not applying — including, possibly, a new close
    requirement.

    **Derived from `hs.PROTOCOL_VERSION`, never a literal.** The first version of
    this test hard-coded `"3"` as "higher", which was true while the gate
    implemented v2 and became a test of nothing the day the gate shipped v3 — the
    assertion still passed by asserting the opposite of what it meant. A test whose
    fixture encodes the value under test measures the fixture.
    """
    ours = hs.PROTOCOL_VERSION
    assert (
        hs.protocol_refusal(_header(**{"HANDSHAKE-PROTOCOL": str(ours + 1)}))
        is not None
    )
    assert hs.protocol_refusal(_header(**{"HANDSHAKE-PROTOCOL": "99"})) is not None
    # Our own version and older ones are fine.
    assert hs.protocol_refusal(_header(**{"HANDSHAKE-PROTOCOL": str(ours)})) is None
    for older in range(1, ours):
        assert (
            hs.protocol_refusal(_header(**{"HANDSHAKE-PROTOCOL": str(older)})) is None
        )
    assert hs.protocol_refusal(_header(**{"HANDSHAKE-PROTOCOL": None})) is None
    # A non-integer is refused too rather than silently ignored.
    assert hs.protocol_refusal(_header(**{"HANDSHAKE-PROTOCOL": "two"})) is not None


def _record_with_a_complete_close_one_version_ahead(root: Path, hs: ModuleType) -> Path:
    """A round that CLOSES on every rule this gate implements — v5's included — one
    of whose laps declares a protocol one version above what the gate implements.

    **Complete under v5 on purpose.** The first version omitted
    ``HANDSHAKE-PEER-VERDICT-SOURCE``, so a file declaring 6 was refused by row C41
    (6 is "5 or more") and the C15 tests passed with the version refusal deleted —
    the revert probe reported them VACUOUS. The version must be the ONLY fault here.
    """
    for sub in ("outbound", "inbound", "verified"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    (root / "verified" / "round-99-lap-02.md").write_text(
        _header(
            **{
                "HANDSHAKE-ROUND": "99",
                "HANDSHAKE-LAP": "2",
                "HANDSHAKE-FROM": "platterpus",
            }
        )
        + "\n**GO on 5bc654d**\n",
        encoding="utf-8",
    )
    (root / "inbound" / "round-99-lap-03.md").write_text(
        _header(
            **{
                "HANDSHAKE-ROUND": "99",
                "HANDSHAKE-LAP": "3",
                "HANDSHAKE-FROM": "cyanrip-fork",
                "HANDSHAKE-PROTOCOL": str(hs.PROTOCOL_VERSION + 1),
                hs.PEER_VERDICT_SOURCE_FIELD: "round-99-lap-02.md at platterpus@abc1234",
            }
        )
        + "\n**GO on 5bc654d**\n",
        encoding="utf-8",
    )
    return root


def test_C15_the_GATE_refuses_a_higher_protocol_not_only_the_helper(
    hs: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """C15 is a statement about the GATE — *"refuse rather than guess"* — and the
    test above only proves the helper returns a reason.

    That gap was real. Until 2026-09-22 ``protocol_refusal`` had one caller,
    ``--check``; ``round_status`` and ``--release-gate`` read a verdict out of a
    file one version ahead and closed the round on it. Measured in the round-24
    rehearsal: our v4 GO plus a peer v5 GO read CLOSED and the release gate exited
    0, while ``--check`` refused the same lap. The row passed throughout, because
    its test asserted the helper — a *requested* thing standing in for a
    *happened* one (``CLAUDE.md``).
    """
    root = _record_with_a_complete_close_one_version_ahead(tmp_path / "hs", hs)
    lines = hs.round_status(root)
    assert any(ln.startswith("round-99:") and ln.endswith("OPEN") for ln in lines), (
        lines
    )
    assert any(ln.startswith("  refused inbound/round-99-lap-03.md") for ln in lines), (
        lines
    )
    # `--status` is the gate's verdict on the round from protocol v8; the release
    # gate permits (§6b, E1) and names the round it could not close.
    assert hs.main(["--status", "--handshake-dir", str(root)]) == 1
    capsys.readouterr()
    assert hs.main(["--release-gate", "--handshake-dir", str(root)]) == 0
    assert "round-99:" in capsys.readouterr().err


def test_C15_the_gate_and_the_checker_give_ONE_answer(
    hs: ModuleType, tmp_path: Path
) -> None:
    """The relation, not either surface: no round containing a file ``--check``
    refuses on version grounds may read CLOSED. Tested at both a higher version
    and our own, so the property cannot pass by refusing everything."""
    ahead = _record_with_a_complete_close_one_version_ahead(tmp_path / "a", hs)
    ahead_file = ahead / "inbound" / "round-99-lap-03.md"
    assert hs.protocol_refusal(ahead_file.read_text(encoding="utf-8")) is not None
    assert not any(ln.endswith("CLOSED") for ln in hs.round_status(ahead))

    level = _record_with_one_closed_round(tmp_path / "b")
    for path in (level / "inbound").glob("*.md"):
        assert hs.protocol_refusal(path.read_text(encoding="utf-8")) is None
    assert any(ln.endswith("CLOSED") for ln in hs.round_status(level)), (
        "the positive control failed — a gate that refuses at every version passes "
        "the half above for the wrong reason"
    )


# --- C37-C42: protocol v5 (§5b / §5c) ------------------------------------------


def _v5_lap(hs: ModuleType, sender: str, lap: int, **overrides: str | None) -> str:
    """A complete closing header declaring v5, for round 99."""
    fields: dict[str, str | None] = {
        "HANDSHAKE-PROTOCOL": str(hs.PEER_VERDICT_SOURCE_FROM_PROTOCOL),
        "HANDSHAKE-ROUND": "99",
        "HANDSHAKE-LAP": str(lap),
        "HANDSHAKE-FROM": sender,
        hs.PEER_VERDICT_SOURCE_FIELD: "none — no lap of the peer's exists yet",
    }
    fields.update(overrides)
    return _header(**fields) + f"\nlap {lap} body\n"


def _v5_world(
    hs: ModuleType, root: Path, laps: list[tuple[str, int, dict[str, str | None]]]
) -> Path:
    """Write ``(direction, lap, overrides)`` laps as ``round-99-lap-LL.md``."""
    for sub in ("outbound", "inbound", "verified"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    for direction, lap, overrides in laps:
        sender = "cyanrip-fork" if direction == "inbound" else "platterpus"
        (root / direction / f"round-99-lap-{lap:02d}.md").write_text(
            _v5_lap(hs, sender, lap, **overrides), encoding="utf-8"
        )
    return root


def _we_spoke_first_and_they_closed(
    hs: ModuleType, root: Path, **their_close: str | None
) -> Path:
    """The case §5b exists for: their lap 1 OPEN, our lap 2 GO (transcribing their
    OPEN, because their answer did not exist yet), their lap 3 GO."""
    return _v5_world(
        hs,
        root,
        [
            (
                "inbound",
                1,
                {"HANDSHAKE-VERDICT": "OPEN", "HANDSHAKE-PEER-VERDICT": "OPEN"},
            ),
            (
                "outbound",
                2,
                {
                    "HANDSHAKE-PEER-VERDICT": "OPEN",
                    hs.PEER_VERDICT_SOURCE_FIELD: "round-99-lap-01.md at cyanrip@abc1234",
                },
            ),
            (
                "inbound",
                3,
                {
                    hs.PEER_VERDICT_SOURCE_FIELD: "round-99-lap-02.md at platterpus@def5678",
                    **their_close,
                },
            ),
        ],
    )


def _state(lines: list[str]) -> str:
    rows = [ln for ln in lines if ln.startswith("round-99:")]
    assert len(rows) == 1, lines
    return "CLOSED" if rows[0].endswith("CLOSED") else "OPEN"


def test_C40_a_newer_peer_lap_closes_the_round_and_both_are_printed(
    hs: ModuleType, tmp_path: Path
) -> None:
    """C40 — *"the §5b lap is newer than the one the source names → allow, resolved
    on the peer lap's own declaration, and print both."* This is the whole of v5's
    saving: under v4 this round needs one more lap of ours whose only content is a
    copy of their GO."""
    root = _we_spoke_first_and_they_closed(hs, tmp_path / "hs")
    lines = hs.round_status(root)
    assert _state(lines) == "CLOSED", lines
    superseded = [ln for ln in lines if "superseded by the newer" in ln]
    assert superseded and "round-99-lap-03.md" in superseded[0], lines
    assert "OPEN from lap 1" in superseded[0], superseded


def test_C40_the_same_files_declaring_4_do_NOT_close(
    hs: ModuleType, tmp_path: Path
) -> None:
    """The contrast that makes C40 mean something: v4 semantics are unchanged for a
    file that declares 4. If this closed, v5 would have been applied to files that
    did not ask for it — the C29 reasoning, from the other side."""
    root = _we_spoke_first_and_they_closed(hs, tmp_path / "hs")
    for path in [*root.glob("*/round-99-lap-*.md")]:
        text = path.read_text(encoding="utf-8").replace(
            f"HANDSHAKE-PROTOCOL: {hs.PEER_VERDICT_SOURCE_FROM_PROTOCOL}\n",
            "HANDSHAKE-PROTOCOL: 4\n",
        )
        path.write_text(text, encoding="utf-8")
    assert _state(hs.round_status(root)) == "OPEN"


def _they_opened_and_we_closed(hs: ModuleType, root: Path) -> Path:
    """Round 24's exact shape: their lap 1 GO transcribing ``none`` (nothing of ours
    existed), our lap 2 GO transcribing their lap 1. Closes on OUR gate at lap 2."""
    return _v5_world(
        hs,
        root,
        [
            ("inbound", 1, {"HANDSHAKE-PEER-VERDICT": "none"}),
            (
                "outbound",
                2,
                {hs.PEER_VERDICT_SOURCE_FIELD: "round-99-lap-01.md at cyanrip@abc1234"},
            ),
        ],
    )


def test_a_close_one_lap_before_a_literal_peer_gate_SAYS_so(
    hs: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Round 24 closed on our gate at lap 2 and on the fork's at lap 3, and our
    output said a bare CLOSED — so a lap of ours promised one close and our code
    acted on the other. The round still closes (both declared GO); the line says
    which close it is, on `--status` and on an allowed release."""
    root = _they_opened_and_we_closed(hs, tmp_path / "hs")
    lines = hs.round_status(root)
    assert _state(lines) == "CLOSED", lines
    early = [ln for ln in lines if "one lap before" in ln]
    assert len(early) == 1, lines
    assert (
        "inbound/round-99-lap-01.md does not list outbound/round-99-lap-02.md"
        in (early[0])
    )
    assert early[0].startswith(hs.SOURCE_LINE_PREFIX)
    assert not early[0].endswith("OPEN")
    capsys.readouterr()
    assert hs.main(["--release-gate", "--handshake-dir", str(root)]) == 0
    assert "one lap before" in capsys.readouterr().out


def test_a_close_one_lap_before_is_not_warned_about_when_the_peer_is_on_6(
    hs: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Rounds 28 and 29 had this shape at protocol 6 and each printed *"hold a release
    for that lap"* for a lap of the fork's that never came: v6 dropped step 1's
    enumeration requirement, and their gate closed round 28 on our lap 9 with no lap
    10 (`cyanrip@18f79dc5:docs/handshake/STATUS.md:65`). The same files declaring 5
    still print it, the test above; here they declare 6 and it must not."""
    root = _they_opened_and_we_closed(hs, tmp_path / "hs")
    for path in root.glob("*/round-99-lap-*.md"):
        text = path.read_text(encoding="utf-8")
        six = text.replace(
            f"HANDSHAKE-PROTOCOL: {hs.PEER_VERDICT_SOURCE_FROM_PROTOCOL}\n",
            f"HANDSHAKE-PROTOCOL: {hs.ENUMERATION_NOT_REQUIRED_FROM_PROTOCOL}\n",
        )
        assert six != text, f"{path.name}: the protocol line was not rewritten"
        path.write_text(six, encoding="utf-8")
    lines = hs.round_status(root)
    assert _state(lines) == "CLOSED", lines
    # The floor: the close still rests on §5b step 3, so the note's one trigger held.
    assert any("resolved from outbound/round-99-lap-02.md" in ln for ln in lines), lines
    assert not [ln for ln in lines if "one lap before" in ln], lines
    capsys.readouterr()
    assert hs.main(["--release-gate", "--handshake-dir", str(root)]) == 0
    assert "one lap before" not in capsys.readouterr().out


def test_the_enumeration_rule_reads_the_declared_protocol(hs: ModuleType) -> None:
    """The predicate alone, including the doubt case: no declaration warns."""
    assert hs.peer_gate_needs_enumeration("HANDSHAKE-PROTOCOL: 5\n")
    assert not hs.peer_gate_needs_enumeration("HANDSHAKE-PROTOCOL: 6\n")
    assert not hs.peer_gate_needs_enumeration("HANDSHAKE-PROTOCOL: 7\n")
    assert hs.peer_gate_needs_enumeration("no header at all\n")


def test_a_close_both_gates_agree_on_prints_no_early_note(
    hs: ModuleType, tmp_path: Path
) -> None:
    """The contrast: when the peer's closing lap LISTS ours (their lap 3 naming our
    lap 2), a literal gate sees what ours sees and there is nothing to say. Without
    this the note could fire on every v5 close and would mean nothing."""
    root = _we_spoke_first_and_they_closed(hs, tmp_path / "hs")
    lines = hs.round_status(root)
    assert _state(lines) == "CLOSED", lines
    assert not [ln for ln in lines if "one lap before" in ln], lines


def test_C42_a_v5_close_prints_which_lap_each_peer_verdict_came_from(
    hs: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """C42 — a close resting on a file in the peer's tree must name it, on
    ``--status`` AND on an allowed release, or it cannot be audited later."""
    root = _we_spoke_first_and_they_closed(hs, tmp_path / "hs")
    lines = hs.round_status(root)
    sources = [ln for ln in lines if ln.startswith(hs.SOURCE_LINE_PREFIX)]
    assert any(
        "resolved from inbound/round-99-lap-03.md (GO)" in ln for ln in sources
    ), lines
    assert any(
        "resolved from outbound/round-99-lap-02.md (GO)" in ln for ln in sources
    ), lines
    capsys.readouterr()
    assert hs.main(["--release-gate", "--handshake-dir", str(root)]) == 0
    out = capsys.readouterr().out
    assert "resolved from inbound/round-99-lap-03.md" in out, out
    assert "release allowed" in out, out
    # And no source line may be counted as an open round by the gate.
    assert not any(ln.endswith("OPEN") for ln in sources), sources


def test_C42_holds_on_the_PRERELEASE_path_too_because_every_v0_release_takes_it(
    hs: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Until protocol v8 `release.yml` ran `--release-gate --prerelease` for every
    `v0.*` tag, a separate path from the strict one the C42 test above drives. From
    v8 there is one path and `--prerelease` is accepted and ignored (§6b), so this
    holds that a workflow still passing it gets the same source lines and the same
    one-lap-early note."""
    root = _we_spoke_first_and_they_closed(hs, tmp_path / "hs")
    capsys.readouterr()
    assert (
        hs.main(["--release-gate", "--prerelease", "--handshake-dir", str(root)]) == 0
    )
    out = capsys.readouterr().out
    assert "resolved from inbound/round-99-lap-03.md" in out, out
    assert "release allowed" in out, out

    early = _they_opened_and_we_closed(hs, tmp_path / "early")
    capsys.readouterr()
    assert (
        hs.main(["--release-gate", "--prerelease", "--handshake-dir", str(early)]) == 0
    )
    assert "one lap before" in capsys.readouterr().out


def test_C39_a_transcription_that_disagrees_with_its_source_refuses_naming_both(
    hs: ModuleType, tmp_path: Path
) -> None:
    """C39 — the named source and the transcription must agree; refuse naming both
    values and both files."""
    root = _v5_world(
        hs,
        tmp_path / "hs",
        [
            ("inbound", 1, {"HANDSHAKE-VERDICT": "HOLD"}),
            ("outbound", 2, {hs.PEER_VERDICT_SOURCE_FIELD: "round-99-lap-01.md"}),
        ],
    )
    lines = hs.round_status(root)
    assert _state(lines) == "OPEN"
    c39 = [ln for ln in lines if "row C39" in ln]
    assert c39, lines
    assert (
        "HANDSHAKE-PEER-VERDICT: GO" in c39[0] and "HANDSHAKE-VERDICT: HOLD" in c39[0]
    )
    assert (
        "outbound/round-99-lap-02.md" in c39[0]
        and "inbound/round-99-lap-01.md" in c39[0]
    )


@pytest.mark.parametrize("ready", ["no — held by the operator", None])
def test_C38_an_unreleased_candidate_refuses_NAMING_the_lap_and_the_value(
    hs: ModuleType, tmp_path: Path, ready: str | None
) -> None:
    """C38 — the §5b candidate must declare READY-TO-READ: yes; refuse naming the lap
    and the value read, and treat an absent field as no (§5c)."""
    root = _we_spoke_first_and_they_closed(
        hs, tmp_path / "hs", **{"HANDSHAKE-READY-TO-READ": ready}
    )
    lines = hs.round_status(root)
    assert _state(lines) == "OPEN"
    c38 = [ln for ln in lines if "row C38" in ln]
    assert c38 and "round-99-lap-03.md" in c38[0], lines
    shown = "absent" if ready is None else repr(ready)
    assert shown in c38[0], c38[0]


def test_C37_a_peer_file_that_is_not_an_enumerated_lap_is_never_read(
    hs: ModuleType, tmp_path: Path
) -> None:
    """C37 — §5b reads a lap this gate enumerates, never any file it happens to
    hold. A file declaring ``HANDSHAKE-FROM`` twice is not a lap (§5a), so it must
    not supply a verdict even when it is the newest file and says GO."""
    root = _we_spoke_first_and_they_closed(hs, tmp_path / "hs")
    lap3 = root / "inbound" / "round-99-lap-03.md"
    lap3.write_text(
        lap3.read_text(encoding="utf-8") + "HANDSHAKE-FROM: cyanrip-fork\n",
        encoding="utf-8",
    )
    assert not hs.counts_as_one_lap(lap3.read_text(encoding="utf-8"))
    lines = hs.round_status(root)
    assert _state(lines) == "OPEN", lines
    assert not any("resolved from inbound/round-99-lap-03.md" in ln for ln in lines), (
        lines
    )


def test_C37_with_no_enumerated_peer_lap_the_refusal_says_so(
    hs: ModuleType, tmp_path: Path
) -> None:
    """Step 4: holding no enumerated lap refuses AND names which condition failed."""
    root = _v5_world(hs, tmp_path / "hs", [("outbound", 2, {})])
    (root / "inbound" / "round-99-lap-01.md").write_text(
        _v5_lap(hs, "cyanrip-fork", 1) + "HANDSHAKE-LAP: 1\n", encoding="utf-8"
    )
    lines = hs.round_status(root)
    assert _state(lines) == "OPEN"
    assert any("none is an enumerated lap" in ln and "C37" in ln for ln in lines), lines


@pytest.mark.parametrize(
    "missing", ["HANDSHAKE-PEER-VERDICT", "HANDSHAKE-PEER-VERDICT-SOURCE"]
)
def test_C41_a_v5_file_missing_either_peer_verdict_field_is_refused(
    hs: ModuleType, tmp_path: Path, missing: str
) -> None:
    """C41 — at ``--check`` (any verdict) and at the gate."""
    root = _we_spoke_first_and_they_closed(hs, tmp_path / "hs")
    ours = root / "outbound" / "round-99-lap-02.md"
    kept = [
        ln
        for ln in ours.read_text(encoding="utf-8").splitlines()
        if not ln.startswith(f"{missing}:")
    ]
    ours.write_text("\n".join(kept) + "\n", encoding="utf-8")
    problems = hs.check_wire_header(ours)
    assert any("row C41" in p and missing in p for p in problems), problems
    assert _state(hs.round_status(root)) == "OPEN"
    # And a v4 file without the source field is NOT refused for it: C41 binds a
    # file that declares 5, and v4 never had the field.
    v4 = tmp_path / "v4.md"
    v4.write_text(_header(**{"HANDSHAKE-PROTOCOL": "4"}), encoding="utf-8")
    assert not any("C41" in p for p in hs.check_wire_header(v4))


def test_the_source_parser_never_raises_and_reads_the_committed_spellings(
    hs: ModuleType,
) -> None:
    """``HANDSHAKE-PEER-VERDICT-SOURCE`` is free text written by two projects."""
    assert hs.parse_source("round-24-lap-03.md at cyanrip@e5008c9").lap == 3
    assert hs.parse_source("their lap 3, read at cyanrip@e5008c9").lap == 3
    assert hs.parse_source("none — no lap of yours exists").none_declared
    assert hs.parse_source("**none**").none_declared
    unplaceable = hs.parse_source("their closing file")
    assert unplaceable.lap is None and not unplaceable.none_declared
    for junk in ("", "   ", "lap", "round-x-lap-y", "\x00", "lap -1"):
        hs.parse_source(junk)


# --- C23 / C24: what a lap says it holds (v3/v4, binding since round 9) ---------


# --- rows C21 to C36: the v3/v4 rows ------------------------------------------------
#
# **Until 2026-12-24 fourteen of these had no named test here, and the note that said so
# called them rows the gate "is supposed to implement and this file has never run".**
# Running them (TASKS R158) showed why that is not the same as "implemented": the gate
# read none of C25, C26, C30, C31 and C33, refused every WITHDRAWN lap as an unknown
# word, and never compared a digest at a close. A list of untested rules is a list of
# rules nobody knows the state of.


def _status_line(lines: list[str], num: int) -> str:
    return next(ln for ln in lines if ln.startswith(f"round-{num}: "))


def _digest_of(hs: ModuleType, *paths: Path) -> str:
    rd = hs._round_digest()
    return f"sha256/16 {rd.digest_of([rd._row_for(p) for p in paths])} over {len(paths)} lap(s)"


def _round_that_closes(hs: ModuleType, root: Path) -> tuple[Path, Path, Path]:
    """Round 60 in three laps: theirs OPEN, ours GO, theirs GO, each later one
    declaring the digest of the laps before it. Two-sided, released, and CLOSED."""
    for name in ("outbound", "inbound", "verified"):
        (root / name).mkdir(parents=True)
    common = {"HANDSHAKE-ROUND": "60"}
    one = root / "inbound" / "round-60-lap-01.md"
    two = root / "outbound" / "round-60-lap-02.md"
    three = root / "inbound" / "round-60-lap-03.md"
    fork = {**common, "HANDSHAKE-FROM": "cyanrip-fork"}
    one.write_text(
        _header(**fork, **{"HANDSHAKE-LAP": "1", "HANDSHAKE-VERDICT": "OPEN"}),
        encoding="utf-8",
    )
    two.write_text(
        _header(**common, **{"HANDSHAKE-ROUND-DIGEST": _digest_of(hs, one)}),
        encoding="utf-8",
    )
    three.write_text(
        _header(
            **fork,
            **{
                "HANDSHAKE-LAP": "3",
                "HANDSHAKE-ROUND-DIGEST": _digest_of(hs, one, two),
            },
        ),
        encoding="utf-8",
    )
    return one, two, three


def test_C21_unequal_digests_do_not_close_a_round(
    hs: ModuleType, tmp_path: Path
) -> None:
    """C21 — *"`HANDSHAKE-ROUND-DIGEST` present on both sides and **unequal** → refuse;
    the round is `RECONCILE` and **may not close**."*

    The two sides' digests cover different laps by construction, so "unequal" is
    measured as §5a defines it: a digest that does not reproduce from the record."""
    one, _two, _three = _round_that_closes(hs, tmp_path)
    assert _status_line(hs.round_status(tmp_path), 60).endswith("CLOSED"), (
        hs.round_status(tmp_path)
    )
    # The copy of lap 1 we hold is no longer the one both closing laps digested.
    one.write_text(one.read_text(encoding="utf-8") + "\nedited\n", encoding="utf-8")
    lines = hs.round_status(tmp_path)
    assert _status_line(lines, 60).endswith("OPEN"), lines
    assert any("RECONCILE" in ln and "C21" in ln for ln in lines), lines


def test_C22_a_close_while_the_round_is_RECONCILE_names_both_digests(
    hs: ModuleType, tmp_path: Path
) -> None:
    """C22 — *"a close attempted while the round is `RECONCILE` → refuse, naming both
    digests."* Declared and computed, so the reader can tell whose record moved."""
    one, two, _three = _round_that_closes(hs, tmp_path)
    declared = _digest_of(hs, one).split()[1]
    one.write_text(one.read_text(encoding="utf-8") + "\nedited\n", encoding="utf-8")
    computed = _digest_of(hs, one).split()[1]
    assert declared != computed
    line = next(
        ln for ln in hs.round_status(tmp_path) if "RECONCILE" in ln and two.name in ln
    )
    assert declared in line and computed in line, line


def test_no_close_since_the_digest_rule_was_read_rests_on_two_records(
    hs: ModuleType,
) -> None:
    """The floor of :data:`DIGEST_GATED_FROM_ROUND` is where the record needs it to be:
    round 19 closed on a digest that does not reproduce, and none since does."""
    lines = hs.round_status()
    assert not [ln for ln in lines if "RECONCILE" in ln]
    closing = _REPO_ROOT / "docs" / "handshake" / "verified" / "round-19-lap-04.md"
    record = [
        path
        for sub in ("outbound", "inbound", "verified")
        for path in (_REPO_ROOT / "docs" / "handshake" / sub).glob("round-19*.md")
    ]
    assert hs.digest_blocker(closing, record) is not None, (
        "round 19's closing lap reproduces now: lower DIGEST_GATED_FROM_ROUND"
    )


def test_C23_a_round_9_file_without_INBOUND_HELD_is_refused(
    hs: ModuleType, tmp_path: Path
) -> None:
    """C23 — *"`HANDSHAKE-INBOUND-HELD` absent on a round ≥ 9 file → refuse; silence
    about what you hold is the failure this field exists for."*

    At ``--check`` on any verdict, and at the gate on a close. **Binding since round
    9 and never enforced until 2026-09-25**: the coverage check exempted every v3/v4
    row as pending, so no test asked, and both sides carried the field by habit.
    """
    path = tmp_path / "round-09-lap-02.md"
    path.write_text(_header(**{"HANDSHAKE-INBOUND-HELD": None}), encoding="utf-8")
    problems = hs.check_wire_header(path)
    assert any("HANDSHAKE-INBOUND-HELD" in p and "row C23" in p for p in problems), (
        problems
    )
    blockers = hs.close_blockers(path.read_text(encoding="utf-8"), round_hint=9)
    assert any("row C23" in b for b in blockers), blockers
    # A HOLD is refused at --check too: the row is about the file, not the close.
    path.write_text(
        _header(**{"HANDSHAKE-INBOUND-HELD": None, "HANDSHAKE-VERDICT": "HOLD"}),
        encoding="utf-8",
    )
    assert any("row C23" in p for p in hs.check_wire_header(path))
    # And round 8 predates the row.
    early = tmp_path / "round-08-lap-02.md"
    early.write_text(
        _header(**{"HANDSHAKE-INBOUND-HELD": None, "HANDSHAKE-ROUND": "8"}),
        encoding="utf-8",
    )
    assert not any("C23" in p for p in hs.check_wire_header(early))


def test_C24_INBOUND_HELD_none_is_a_claim_and_is_allowed(
    hs: ModuleType, tmp_path: Path
) -> None:
    """C24 — *"`HANDSHAKE-INBOUND-HELD: none` → allow — `none` is a claim, and a legal
    one."* The positive control for C23: a check that refused the value `none` would
    make an opener unwritable."""
    path = tmp_path / "round-09-lap-02.md"
    path.write_text(_header(**{"HANDSHAKE-INBOUND-HELD": "none"}), encoding="utf-8")
    assert hs.check_wire_header(path) == []
    assert hs.close_blockers(path.read_text(encoding="utf-8"), round_hint=9) == []


@pytest.mark.parametrize(
    "field",
    [
        "HANDSHAKE-FROM-REPO",
        "HANDSHAKE-FROM-COMMIT",
        "HANDSHAKE-TO-REPO",
        "HANDSHAKE-TO-VERSION",
    ],
)
def test_C25_a_round_9_file_missing_an_addressing_field_is_refused_naming_it(
    hs: ModuleType, tmp_path: Path, field: str
) -> None:
    """C25 — *"a round ≥ 9 file missing any of `FROM-REPO` / `FROM-COMMIT` / `TO-REPO` /
    `TO-VERSION` → refuse, naming the field."* On any verdict, and not before 9."""
    for verdict in ("GO", "HOLD", "OPEN"):
        path = tmp_path / "round-09-lap-02.md"
        path.write_text(
            _header(**{field: None, "HANDSHAKE-VERDICT": verdict}), encoding="utf-8"
        )
        problems = hs.check_wire_header(path)
        assert any(field in p and "row C25" in p for p in problems), problems
    blockers = hs.close_blockers(_header(**{field: None}), round_hint=9)
    assert any(field in b and "row C25" in b for b in blockers), blockers
    old = _header(**{field: None, "HANDSHAKE-ROUND": "8"})
    assert hs.close_blockers(old, round_hint=8) == []


def test_the_C25_exemptions_are_exact_and_may_only_shrink(hs: ModuleType) -> None:
    """Each pinned file is still in the record and still breaks the row (see C23's)."""
    import hashlib

    by_hash = {
        hashlib.sha256(path.read_bytes()).hexdigest(): path
        for sub in ("outbound", "inbound", "verified")
        for path in (_REPO_ROOT / "docs" / "handshake" / sub).glob("round-*.md")
    }
    for digest in hs.ADDRESSING_EXEMPT_SHA256:
        assert digest in by_hash, f"exempted {digest[:16]}… is no longer in the record"
        fields = hs.wire_fields(by_hash[digest].read_text(encoding="utf-8"))
        assert any(key not in fields for key in hs.ADDRESSING_FIELDS), (
            f"{by_hash[digest].name} declares all four — drop its exemption"
        )
    assert len(hs.ADDRESSING_EXEMPT_SHA256) <= 18, "this set may only shrink"


def test_C26_a_file_addressed_to_another_repository_is_not_acted_on(
    hs: ModuleType, tmp_path: Path
) -> None:
    """C26 — *"a file whose `TO-REPO` does not name this repository → **do not act on
    it**."* Read from the sender: ours go to the fork, theirs come to us. Spelling the
    same address another way is not another address."""
    path = tmp_path / "round-09-lap-02.md"
    for sender, address in (
        ("cyanrip-fork", "https://github.com/rmccann-hub/cyanrip"),
        ("cyanrip-fork", "https://github.com/someone-else/Platterpus"),
        ("platterpus", "https://github.com/rmccann-hub/Platterpus"),
    ):
        text = _header(**{"HANDSHAKE-FROM": sender, "HANDSHAKE-TO-REPO": address})
        path.write_text(text, encoding="utf-8")
        assert any("row C26" in p for p in hs.check_wire_header(path)), (
            sender,
            address,
        )
        assert any("row C26" in b for b in hs.close_blockers(text, round_hint=9))
    for address in (
        "https://github.com/rmccann-hub/platterpus",
        "https://github.com/rmccann-hub/Platterpus.git",
        "https://github.com/rmccann-hub/Platterpus/",
    ):
        text = _header(
            **{"HANDSHAKE-FROM": "cyanrip-fork", "HANDSHAKE-TO-REPO": address}
        )
        path.write_text(text, encoding="utf-8")
        assert hs.check_wire_header(path) == [], address


def _withdraw(path: Path, reason: str | None) -> None:
    """Rewrite a lap as a withdrawal, keeping every other line it had."""
    text = path.read_text(encoding="utf-8")
    line = f"HANDSHAKE-WITHDRAWN-REASON: {reason}\n" if reason else ""
    path.write_text(
        text.replace(
            "HANDSHAKE-VERDICT: GO\n", f"HANDSHAKE-VERDICT: WITHDRAWN\n{line}"
        ),
        encoding="utf-8",
    )


def test_C27_a_withdrawn_round_approves_nothing(hs: ModuleType, tmp_path: Path) -> None:
    """C27 — *"a release naming a round whose latest verdict is `WITHDRAWN` → refuse — a
    withdrawn round approved nothing, so a release cannot cite it."*

    What a release of ours cites is the round that approved ``FORK_PIN``, and that is
    held to a round the gate prints as CLOSED. So the row is this: a withdrawn round is
    over, says why, and is never CLOSED, however many GOs came before or after it."""
    _one, _two, three = _round_that_closes(hs, tmp_path)
    _withdraw(three, "the rig is gone")
    lines = hs.round_status(tmp_path)
    assert _status_line(lines, 60).endswith("-> WITHDRAWN"), lines
    assert any("the rig is gone" in ln for ln in lines), lines
    # Terminal (§4): a later GO does not turn it into an approval.
    late = tmp_path / "outbound" / "round-60-lap-04.md"
    late.write_text(
        _header(**{"HANDSHAKE-ROUND": "60", "HANDSHAKE-LAP": "4"}), encoding="utf-8"
    )
    lines = hs.round_status(tmp_path)
    assert _status_line(lines, 60).endswith("-> WITHDRAWN"), lines
    assert any("illegal transition refused" in ln and late.name in ln for ln in lines)


def test_C27_the_round_our_pin_cites_is_one_the_gate_calls_CLOSED(
    hs: ModuleType,
) -> None:
    """The other half, on the real record: the approval names a CLOSED round."""
    from platterpus.handshake_approval import APPROVED_BY_ROUND

    assert _status_line(hs.round_status(), APPROVED_BY_ROUND).endswith("CLOSED")


def test_C28_WITHDRAWN_without_a_reason_is_refused(
    hs: ModuleType, tmp_path: Path
) -> None:
    """C28 — *"`HANDSHAKE-VERDICT: WITHDRAWN` with no `HANDSHAKE-WITHDRAWN-REASON` →
    refuse."* And it does not end the round. With one, the lap is a good lap: until
    2026-12-24 this gate refused the word itself, reason or not."""
    _one, _two, three = _round_that_closes(hs, tmp_path)
    _withdraw(three, None)
    assert any("row C28" in p for p in hs.check_wire_header(three))
    assert _status_line(hs.round_status(tmp_path), 60).endswith("OPEN")
    path = tmp_path / "round-09-lap-02.md"
    path.write_text(_header(), encoding="utf-8")
    _withdraw(path, "the rig is gone")
    assert hs.check_wire_header(path) == []


def test_the_C23_exemptions_are_exact_and_may_only_shrink(hs: ModuleType) -> None:
    """Each pinned file must exist in the record and still lack the field.

    A sent file is never edited, so a historical miss is recorded rather than
    repaired — and a record of it that outlives its subject silently exempts
    whatever takes that hash next. None can: the pin is the file's exact bytes.
    """
    import hashlib

    by_hash = {
        hashlib.sha256(path.read_bytes()).hexdigest(): path
        for sub in ("outbound", "inbound", "verified")
        for path in (_REPO_ROOT / "docs" / "handshake" / sub).glob("round-*.md")
    }
    for digest in hs.INBOUND_HELD_EXEMPT_SHA256:
        assert digest in by_hash, f"exempted {digest[:16]}… is no longer in the record"
        text = by_hash[digest].read_text(encoding="utf-8")
        assert hs.INBOUND_HELD_FIELD not in hs.wire_fields(text), (
            f"{by_hash[digest].name} now declares the field — drop its exemption"
        )
    assert len(hs.INBOUND_HELD_EXEMPT_SHA256) <= 1, "this set may only shrink"


def test_C29_a_lap_declaring_a_lower_protocol_than_its_record_is_refused(
    hs: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C29 — *"a lap declaring a **lower** `HANDSHAKE-PROTOCOL` than an earlier lap of
    the same record → refuse."* The real case, and what it costs the rest of the round,
    are in ``tests/test_handshake_c29.py``."""
    for name in ("OUTBOUND_DIR", "INBOUND_DIR", "VERIFIED_DIR"):
        folder = tmp_path / name
        folder.mkdir()
        monkeypatch.setattr(hs, name, folder)
    common = {"HANDSHAKE-ROUND": "60"}
    theirs = hs.INBOUND_DIR / "round-60-lap-01.md"
    theirs.write_text(
        _header(
            **common,
            **{
                "HANDSHAKE-LAP": "1",
                "HANDSHAKE-PROTOCOL": "4",
                "HANDSHAKE-FROM": "cyanrip-fork",
            },
        ),
        encoding="utf-8",
    )
    ours = hs.OUTBOUND_DIR / "round-60-lap-02.md"
    for declared, refused in (("3", True), ("4", False)):
        ours.write_text(
            _header(**common, **{"HANDSHAKE-PROTOCOL": declared}), encoding="utf-8"
        )
        problems = hs.check_wire_header(ours)
        assert any("C29" in p for p in problems) is refused, problems


_OVERRIDE = {
    "HANDSHAKE-OVERRIDE": "R7 — this round runs past lap 21",
    "HANDSHAKE-OVERRIDE-BY": "operator, 2026-12-24",
    "HANDSHAKE-OVERRIDE-WHY": "the run it waits on takes longer than the round",
}


def test_C30_a_lap_past_21_needs_a_recorded_override(hs: ModuleType) -> None:
    """C30 — *"lap number > 21 with no recorded override → refuse (§6a-bis R7)."* The
    override has to be of THIS rule: *"a single override cannot suspend the rules"*."""

    def refused(**fields: str) -> bool:
        blockers = hs.close_blockers(_header(**fields), round_hint=9)
        return any("row C30" in b for b in blockers)

    assert not refused(**{"HANDSHAKE-LAP": "21"})
    assert refused(**{"HANDSHAKE-LAP": "22"})
    assert not refused(**{"HANDSHAKE-LAP": "22"}, **_OVERRIDE)
    another = {**_OVERRIDE, "HANDSHAKE-OVERRIDE": "R4 — the pin moved mid-round"}
    assert refused(**{"HANDSHAKE-LAP": "22"}, **another)


@pytest.mark.parametrize("part", ["-BY", "-WHY"])
def test_C31_an_override_missing_who_or_why_is_refused(
    hs: ModuleType, tmp_path: Path, part: str
) -> None:
    """C31 — *"`HANDSHAKE-OVERRIDE` present with `-BY` or `-WHY` missing → refuse; an
    override without a weighable reason is not recorded, and an unrecorded override did
    not happen."* So it is not printed as one either."""
    root = tmp_path / "record"
    (root / "outbound").mkdir(parents=True)
    path = root / "outbound" / "round-09-lap-02.md"
    path.write_text(
        _header(**{**_OVERRIDE, f"HANDSHAKE-OVERRIDE{part}": None}), encoding="utf-8"
    )
    problems = hs.check_wire_header(path)
    assert any(f"OVERRIDE{part}" in p and "row C31" in p for p in problems), problems
    assert hs.recorded_overrides(root, [9]) == []


def test_C32_a_complete_override_is_honoured_and_printed_with_the_state(
    hs: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """C32 — *"a valid, complete `HANDSHAKE-OVERRIDE` → **honour it, and print it every
    time the round's state is printed**."* An open round's in full, a finished round's
    counted and named, so that neither is ever silent."""
    _one, two, _three = _round_that_closes(hs, tmp_path)
    two.write_text(_header(**{"HANDSHAKE-ROUND": "61"}, **_OVERRIDE), encoding="utf-8")
    two = two.rename(two.with_name("round-61-lap-02.md"))
    assert hs.check_wire_header(two) == []
    for _ in range(2):  # every time, not once
        assert hs.main(["--status", "--handshake-dir", str(tmp_path)]) == 1
        out = capsys.readouterr().out
        assert "OVERRIDE round 61" in out and _OVERRIDE["HANDSHAKE-OVERRIDE-WHY"] in out
    finished = hs.override_report(["round-61: x  -> CLOSED"], tmp_path)
    assert finished and "1 more" in finished[0] and "61" in finished[0], finished


def test_C33_the_digest_rule_cannot_be_overridden(hs: ModuleType) -> None:
    """C33 — *"an override naming §5a's digest rule → refuse; that rule alone is not
    overridable."* A neighbouring section is not the digest rule."""

    def refused(rule: str) -> bool:
        text = _header(**{**_OVERRIDE, "HANDSHAKE-OVERRIDE": rule})
        return any("row C33" in b for b in hs.close_blockers(text, round_hint=9))

    assert refused("§5a — the digests differ, ship anyway")
    assert refused("the digest rule, for this round")
    assert not refused("R4 — the pin moved mid-round")
    assert not refused("§6a-ter — a stacked override")


def test_C34_a_file_declaring_its_lap_twice_is_no_lap_and_no_error(
    hs: ModuleType, tmp_path: Path
) -> None:
    """C34 — *"a file declaring `HANDSHAKE-LAP` (or `ROUND`, or `FROM`) more than once,
    after fences are stripped → **exclude it from the digest**; it is not a lap. Not an
    error."* Each of the three, and a fenced quotation of all three is still a lap."""
    rd = hs._round_digest()
    lap = tmp_path / "round-09-lap-02.md"
    lap.write_text(_header(), encoding="utf-8")
    for field, value in (("LAP", "3"), ("ROUND", "9"), ("FROM", "platterpus")):
        box = tmp_path / "round-09-lap-03.md"
        box.write_text(
            _header(**{"HANDSHAKE-LAP": "3"}) + f"HANDSHAKE-{field}: {value}\n",
            encoding="utf-8",
        )
        assert [r.declaration.path for r in rd.check_laps([lap, box])] == [lap], field
    box.write_text(
        _header(**{"HANDSHAKE-LAP": "3"}) + "```\n" + _header() + "```\n",
        encoding="utf-8",
    )
    assert len(rd.check_laps([lap, box])) == 2


def test_C35_a_digest_that_counts_its_own_lap_is_refused(
    hs: ModuleType, tmp_path: Path
) -> None:
    """C35 — *"a lap whose declared digest includes itself → refuse; a digest over exact
    bytes cannot cover the file carrying it."* The count alone gives it away."""
    one, two, three = _round_that_closes(hs, tmp_path)
    honest = _digest_of(hs, one, two)
    claims_itself = honest.replace("over 2 lap(s)", "over 3 lap(s)")
    three.write_text(
        three.read_text(encoding="utf-8").replace(honest, claims_itself),
        encoding="utf-8",
    )
    blocker = hs.digest_blocker(three, [one, two, three])
    assert blocker is not None and "over 3, computed" in blocker, blocker


def test_C36_a_peers_digest_is_checked_without_THEIR_lap_not_ours(
    hs: ModuleType, tmp_path: Path
) -> None:
    """C36 — *"verifying a peer's digest by excluding **your own** newest lap rather than
    **theirs** → refuse; the exclusion is of the lap in flight."*

    Their lap 3 covers laps 1 and 2. Ours is lap 2: a checker that dropped ours instead
    would compute it over 1 and 3, and disagree with every honest lap of theirs."""
    one, two, three = _round_that_closes(hs, tmp_path)
    assert hs.digest_blocker(three, [one, two, three]) is None
    three.write_text(
        three.read_text(encoding="utf-8").replace(
            _digest_of(hs, one, two), _digest_of(hs, one, three)
        ),
        encoding="utf-8",
    )
    assert hs.digest_blocker(three, [one, two, three]) is not None


from test_every_inbound_lap_passes_check import _is_answered_miss  # noqa: E402


def test_every_committed_lap_from_round_9_passes_C23(hs: ModuleType) -> None:
    """The sweep over the whole record, both sides, with a floor. It found exactly
    one miss on its first run — our own round-13 verification — which is pinned
    above; every other lap from round 9 to today carries the field."""
    checked = 0
    missing: list[str] = []
    for sub in ("outbound", "inbound", "verified"):
        for path in sorted(
            (_REPO_ROOT / "docs" / "handshake" / sub).glob("round-*.md")
        ):
            num = hs.round_number(path)
            if num is None or num < hs.INBOUND_HELD_FROM_ROUND:
                continue
            checked += 1
            text = path.read_text(encoding="utf-8")
            problems = hs.inbound_field_problems(text, num)
            # A released peer lap refused for ONE named rule alone, pinned by its
            # bytes and answered in our next lap, is recorded, not repaired (a sent
            # lap is never edited, §4a): the same pin, by the same test, as
            # `tests/test_every_inbound_lap_passes_check.py::_MISSES_ANSWERED`.
            if sub == "inbound" and _is_answered_miss(path.name, problems):
                continue
            missing += [f"{sub}/{path.name}: {p}" for p in problems]
    assert checked >= 100, (
        f"only {checked} lap(s) from round 9 on — the sweep is not reading the record"
    )
    assert not missing, missing


# --- C43-C45: protocol v6 (§5e, and C15 across every file) ---------------------


def test_C43_an_OLDER_lap_declaring_a_higher_protocol_refuses_the_round(
    hs: ModuleType, tmp_path: Path
) -> None:
    """C43 — *"any file of the round — the gate's own or the peer's, not only the one
    its verdict is read from — declares a `HANDSHAKE-PROTOCOL` higher than the gate
    implements → refuse the round, naming the file."*

    The file ahead is the OPENER, which no verdict is read from once the round has
    moved on: the case C15 on the newest file alone cannot see, and the one C43 was
    written for (*"a newer lap may lean on a clause of the older one's version"*).
    """
    root = _we_spoke_first_and_they_closed(hs, tmp_path / "hs")
    assert _state(hs.round_status(root)) == "CLOSED", "the positive control"
    opener = root / "inbound" / "round-99-lap-01.md"
    opener.write_text(
        opener.read_text(encoding="utf-8").replace(
            f"HANDSHAKE-PROTOCOL: {hs.PEER_VERDICT_SOURCE_FROM_PROTOCOL}\n",
            f"HANDSHAKE-PROTOCOL: {hs.PROTOCOL_VERSION + 1}\n",
        ),
        encoding="utf-8",
    )
    assert f"HANDSHAKE-PROTOCOL: {hs.PROTOCOL_VERSION + 1}" in opener.read_text(
        encoding="utf-8"
    )
    lines = hs.round_status(root)
    assert _state(lines) == "OPEN", lines
    assert any(ln.startswith("  refused inbound/round-99-lap-01.md") for ln in lines), (
        lines
    )


def _v6(hs: ModuleType, root: Path, **their_close: str | None) -> Path:
    """The §5b close above, every lap re-declared as protocol 6."""
    _we_spoke_first_and_they_closed(hs, root, **their_close)
    for path in root.glob("*/round-99-lap-*.md"):
        text = path.read_text(encoding="utf-8")
        six = text.replace(
            f"HANDSHAKE-PROTOCOL: {hs.PEER_VERDICT_SOURCE_FROM_PROTOCOL}\n",
            f"HANDSHAKE-PROTOCOL: {hs.V6_FIELDS_FROM_PROTOCOL}\n",
        )
        assert six != text, f"{path.name}: the protocol line was not rewritten"
        path.write_text(six, encoding="utf-8")
    return root


def test_C44_a_GO_declaring_6_without_the_ledger_is_refused_naming_the_field(
    hs: ModuleType, tmp_path: Path
) -> None:
    """C44 — *"a file declaring protocol 6 or later and verdict `GO`, with no
    `HANDSHAKE-AGREED-CHANGES` → refuse, naming the field (§5e)."*"""
    root = _v6(hs, tmp_path / "hs", **{"HANDSHAKE-AGREED-CHANGES": None})
    closing = root / "inbound" / "round-99-lap-03.md"
    problems = hs.check_wire_header(closing)
    assert any("HANDSHAKE-AGREED-CHANGES" in p and "row C44" in p for p in problems), (
        problems
    )
    assert _state(hs.round_status(root)) == "OPEN"
    # The same file declaring 5 is not failed for a v6 field (C29's reasoning), and a
    # HOLD declaring 6 owes no ledger: §5e makes it a property of a closing lap.
    five = closing.read_text(encoding="utf-8").replace(
        f"HANDSHAKE-PROTOCOL: {hs.V6_FIELDS_FROM_PROTOCOL}\n", "HANDSHAKE-PROTOCOL: 5\n"
    )
    assert not hs.agreed_changes_blockers(five)
    hold = closing.read_text(encoding="utf-8").replace(
        "HANDSHAKE-VERDICT: GO\n", "HANDSHAKE-VERDICT: HOLD\n"
    )
    assert "HANDSHAKE-VERDICT: HOLD" in hold
    assert not hs.agreed_changes_blockers(hold)


@pytest.mark.parametrize(
    "ledger",
    [
        "none",
        "K1 landed at 1a2b3c4 (PROTOCOL.md v6); the Handshake: qualifier not landed, cyanrip's",
        "our gate at protocol 6 not landed, Platterpus's; +platterpus.17 not landed, cyanrip's",
    ],
)
def test_C45_the_ledger_records_delivery_and_never_gates_the_close(
    hs: ModuleType, tmp_path: Path, ledger: str
) -> None:
    """C45 — *"`HANDSHAKE-AGREED-CHANGES: none`, or a ledger with `not landed`
    entries, on an otherwise complete close → allow; the ledger records delivery and
    does not gate the close."* Asserted at the gate, where a close is decided."""
    root = _v6(hs, tmp_path / "hs", **{"HANDSHAKE-AGREED-CHANGES": ledger})
    lines = hs.round_status(root)
    assert _state(lines) == "CLOSED", lines
    assert hs.check_wire_header(root / "inbound" / "round-99-lap-03.md") == []


def test_C47_a_file_declaring_8_without_inbound_observed_is_refused_naming_it(
    hs: ModuleType, tmp_path: Path
) -> None:
    """C47 — *"a file declaring protocol 8 or later with no
    `HANDSHAKE-INBOUND-OBSERVED` → refuse, naming the field (§5a, E11)."*

    **And not below 8, which is the change.** Until 2026-10-11 our gate required the
    field from 6 (v6 K2) while the fork's never read it, so a lap declaring 6 or 7
    without it closed on their gate and not on ours (our round 30 lap 14 S6). v8
    settles it at 8 for both gates, so this asserts both halves: refused at 8,
    silent at 7 and 6. Every file on the record declaring 6 or 7 carries it anyway.
    """
    root = _v6(hs, tmp_path / "hs", **{"HANDSHAKE-INBOUND-OBSERVED": None})
    closing = root / "inbound" / "round-99-lap-03.md"
    text = closing.read_text(encoding="utf-8")
    declared = f"HANDSHAKE-PROTOCOL: {hs.V6_FIELDS_FROM_PROTOCOL}\n"
    assert declared in text, "the v6 world no longer declares 6"
    eight = text.replace(declared, "HANDSHAKE-PROTOCOL: 8\n")
    problems = hs.inbound_field_problems(eight, 99)
    assert any("HANDSHAKE-INBOUND-OBSERVED" in p and "C47" in p for p in problems), (
        problems
    )
    for below in (7, 6, 5):
        lower = text.replace(declared, f"HANDSHAKE-PROTOCOL: {below}\n")
        assert not any(
            "HANDSHAKE-INBOUND-OBSERVED" in p
            for p in hs.inbound_field_problems(lower, 99)
        ), below
    assert hs.INBOUND_OBSERVED_FROM_PROTOCOL == 8


#: A well-formed ``HANDSHAKE-NEXT-LAP`` for every lap of the v7 world below except
#: the one a test is about. The writer's side: our lap 2 expects their lap 3.
_V7_NEXT_LAP: dict[str, str] = {
    "round-99-lap-01.md": "2 (yours): your reading of our opening; none",
    "round-99-lap-02.md": "3 (yours): your reading; the round closes on it",
    "round-99-lap-03.md": "none — the round closes on this lap",
}


def _v7(hs: ModuleType, root: Path, **their_close: str | None) -> Path:
    """The v6 close above, every lap re-declared as protocol 7 with a NEXT-LAP."""
    _v6(hs, root, **their_close)
    for path in root.glob("*/round-99-lap-*.md"):
        text = path.read_text(encoding="utf-8")
        seven = text.replace(
            f"HANDSHAKE-PROTOCOL: {hs.V6_FIELDS_FROM_PROTOCOL}\n",
            f"HANDSHAKE-PROTOCOL: {hs.V7_FIELDS_FROM_PROTOCOL}\n"
            f"{hs.NEXT_LAP_FIELD}: {_V7_NEXT_LAP[path.name]}\n",
        )
        assert seven != text, f"{path.name}: the protocol line was not rewritten"
        path.write_text(seven, encoding="utf-8")
    return root


def _set_next_lap(path: Path, lines: str | None, field: str) -> None:
    """Replace a lap's NEXT-LAP declaration with ``lines`` (``None`` removes it)."""
    text = path.read_text(encoding="utf-8")
    current = next(ln for ln in text.splitlines() if ln.startswith(f"{field}:"))
    edited = text.replace(f"{current}\n", "" if lines is None else f"{lines}\n")
    assert edited != text or lines == current, f"{path.name}: NEXT-LAP not rewritten"
    path.write_text(edited, encoding="utf-8")


# The cases are the spec's wording, v7 §3: `<n> (ours|yours): <what it carries>;
# <what closes on it, or none>` or `none — <why no lap follows>`, and C46's refusal
# of "one that is neither `<n> (ours)` or `<n> (yours)` followed by `:`, nor `none`".
# The fork pins the same set (cyanrip@872b4156:tests/release_gate.py:3300-3308);
# the identical-duplicate case is ours, from §2 rule 3.
_C46_GOOD: tuple[str, ...] = (
    "4 (yours): your reading; the round closes on it",
    "12 (ours): the closing lap; none",
    "none — the round closes on this lap",
)
#: Each case is the closing lap's whole NEXT-LAP text (``None``: the field is
#: absent). Written out literally rather than built from a list, so the population
#: is fixed in the source and cannot be emptied by a computation.
_C46_REFUSED: tuple[str | None, ...] = (
    None,
    "HANDSHAKE-NEXT-LAP: 4: your reading",
    "HANDSHAKE-NEXT-LAP: yours, lap 4",
    "HANDSHAKE-NEXT-LAP: 4 (theirs): your reading",
    "HANDSHAKE-NEXT-LAP: (yours): your reading",
    "HANDSHAKE-NEXT-LAP: nonesuch",
    "HANDSHAKE-NEXT-LAP: none-of-the-above",
    "HANDSHAKE-NEXT-LAP: 4 (yours): a\nHANDSHAKE-NEXT-LAP: none",
    "HANDSHAKE-NEXT-LAP: none — closes\nHANDSHAKE-NEXT-LAP: none — closes",
)


@pytest.mark.parametrize("value", _C46_GOOD)
def test_C46_a_well_formed_next_lap_closes(
    hs: ModuleType, tmp_path: Path, value: str
) -> None:
    """C46, the allow side: each form §3 defines is accepted on the closing lap."""
    root = _v7(hs, tmp_path / "hs")
    closing = root / "inbound" / "round-99-lap-03.md"
    _set_next_lap(closing, f"{hs.NEXT_LAP_FIELD}: {value}", hs.NEXT_LAP_FIELD)
    assert hs.check_wire_header(closing) == []
    assert _state(hs.round_status(root)) == "CLOSED"


@pytest.mark.parametrize("lines", _C46_REFUSED)
def test_C46_a_file_declaring_7_without_a_usable_next_lap_is_refused_naming_the_field(
    hs: ModuleType, tmp_path: Path, lines: str | None
) -> None:
    """C46 — *"a file declaring protocol 7 or later with no `HANDSHAKE-NEXT-LAP`, or
    one that is neither `<n> (ours)` or `<n> (yours)` followed by `:`, nor `none` →
    refuse, naming the field (§3)."* Asserted at ``--check`` and at the gate, on the
    peer's closing lap, because that is the lap a v7 gate closes on by §5b step 3."""
    root = _v7(hs, tmp_path / "hs")
    closing = root / "inbound" / "round-99-lap-03.md"
    assert _state(hs.round_status(root)) == "CLOSED", "the world must close first"
    _set_next_lap(closing, lines, hs.NEXT_LAP_FIELD)
    problems = hs.check_wire_header(closing)
    assert any(hs.NEXT_LAP_FIELD in p and "C46" in p for p in problems), problems
    assert _state(hs.round_status(root)) == "OPEN"


def test_C46_binds_our_own_lap_too(hs: ModuleType, tmp_path: Path) -> None:
    """§3 says *every* lap of a file declaring 7. Our GO lap without the field keeps
    the round open, so the check is not only a filter on what the fork sends."""
    root = _v7(hs, tmp_path / "hs")
    ours = root / "outbound" / "round-99-lap-02.md"
    _set_next_lap(ours, None, hs.NEXT_LAP_FIELD)
    problems = hs.check_wire_header(ours)
    assert any(hs.NEXT_LAP_FIELD in p and "C46" in p for p in problems), problems
    assert _state(hs.round_status(root)) == "OPEN"


def test_C46_binds_a_lap_of_any_verdict(hs: ModuleType, tmp_path: Path) -> None:
    """§3: *"Required on every lap"*, not every closing lap. Their OPEN lap 1 cannot
    close anything, so only ``--check`` can see the missing field; on a ``GO`` lap
    the close check would report it as well, which is why this test uses an
    ``OPEN`` one (the revert probe found the ``GO`` case could not tell the two
    call sites apart)."""
    root = _v7(hs, tmp_path / "hs")
    opener = root / "inbound" / "round-99-lap-01.md"
    assert "HANDSHAKE-VERDICT: OPEN" in opener.read_text(encoding="utf-8")
    assert hs.check_wire_header(opener) == []
    _set_next_lap(opener, None, hs.NEXT_LAP_FIELD)
    problems = hs.check_wire_header(opener)
    assert any(hs.NEXT_LAP_FIELD in p and "C46" in p for p in problems), problems


#: C48's three shapes: a fence CommonMark recognises and a backtick-only, column-0
#: reading does not. Each wraps the same quoted verdict, under a declared one.
_C48_FENCES: tuple[tuple[str, str], ...] = (
    ("a tilde fence", "~~~\nHANDSHAKE-VERDICT: GO\n~~~\n"),
    ("a fence indented by three spaces", "   ```\nHANDSHAKE-VERDICT: GO\n   ```\n"),
    (
        "a backtick block a shorter backtick line does not close",
        "````\n```\nHANDSHAKE-VERDICT: GO\n````\n",
    ),
)


@pytest.mark.parametrize(
    ("label", "fence"), _C48_FENCES, ids=[a for a, _ in _C48_FENCES]
)
def test_C48_a_field_in_a_commonmark_fence_is_not_a_declaration(
    hs: ModuleType, label: str, fence: str
) -> None:
    """C48 — *"a field line inside a fence that CommonMark recognises and a
    backtick-only, column-0 reading does not … → not a declaration; the gate does not
    read it and the digest does not count it (§2 rule 2, E10)."*

    Both readers, because the row names both: the gate's field reader, and §5a's
    one-lap test the digest applies (``counts_as_one_lap``, the digest's own
    function), which a quoted identity field would disqualify."""
    text = "HANDSHAKE-VERDICT: HOLD\n\n" + fence
    assert hs.wire_verdict(text) == "HOLD", label
    identity = "HANDSHAKE-ROUND: 99\nHANDSHAKE-LAP: 3\nHANDSHAKE-FROM: platterpus\n"
    quoted = fence.replace("HANDSHAKE-VERDICT: GO", identity.rstrip("\n"))
    assert hs.counts_as_one_lap(identity + "\n" + quoted), label


def test_C49_a_field_after_a_fence_never_closed_is_not_a_declaration(
    hs: ModuleType,
) -> None:
    """C49 — *"a field line after a fence that is never closed → not a declaration:
    an unclosed block runs to the end of the file (§2 rule 2, E10)."* Both readers."""
    for opener in ("```", "~~~", "  ```"):
        text = f"HANDSHAKE-VERDICT: HOLD\n\n{opener}\nprose\n\nHANDSHAKE-VERDICT: GO\n"
        assert hs.wire_verdict(text) == "HOLD", opener
        identity = "HANDSHAKE-ROUND: 99\nHANDSHAKE-LAP: 3\nHANDSHAKE-FROM: platterpus\n"
        assert hs.counts_as_one_lap(f"{identity}\n{opener}\n{identity}"), opener


def test_C46_is_not_asked_of_a_file_declaring_6(hs: ModuleType, tmp_path: Path) -> None:
    """The C29 reasoning, at a gate implementing 7: a file declaring 6 asked to be
    read by v6's rules, which have no NEXT-LAP. Round 30's laps declare 6 (v7 §15),
    so this is the case that keeps the current round's record reading as it did."""
    assert hs.PROTOCOL_VERSION >= hs.V7_FIELDS_FROM_PROTOCOL
    root = _v6(hs, tmp_path / "hs")
    closing = root / "inbound" / "round-99-lap-03.md"
    assert hs.NEXT_LAP_FIELD not in closing.read_text(encoding="utf-8")
    assert hs.next_lap_problems(closing.read_text(encoding="utf-8")) == []
    assert hs.check_wire_header(closing) == []
    assert _state(hs.round_status(root)) == "CLOSED"


def test_we_declare_no_protocol_we_have_not_told_the_fork_our_gate_implements(
    hs: ModuleType,
) -> None:
    """v6 §14: *"Neither side declares 6 until both have said, in a lap, that their
    gate implements it."* Implementing and declaring are two constants, and the
    emitter uses the second; every lap of ours in the record declares no more than
    it, so a hand-written header cannot run ahead of the skeleton either."""
    assert hs.DECLARED_PROTOCOL <= hs.PROTOCOL_VERSION
    assert f"HANDSHAKE-PROTOCOL: {hs.DECLARED_PROTOCOL}\n" in hs.emit_outbound(99)
    checked = 0
    for sub in ("outbound", "verified"):
        for path in (_REPO_ROOT / "docs" / "handshake" / sub).glob("round-*.md"):
            declared = hs.declared_protocol(path.read_text(encoding="utf-8"))
            if declared is None:
                continue
            checked += 1
            assert declared <= hs.DECLARED_PROTOCOL, (
                f"{sub}/{path.name} declares {declared}, ahead of DECLARED_PROTOCOL"
            )
    assert checked >= 50, checked


# --- C9 / C10: the rows the fork added in lap 4, which we did not have ---------
# Their lap 6: *"your table has 14 rows, ours has 16 — and the two you are missing
# are the two that found a real gap in our gate."* They were right, and we had the
# same gap: `check_inbound` validated the four identity fields and the GATE never
# did, so a round-8 file declaring GO with every §5 close field and none of
# `HANDSHAKE-FROM` / `-APP-VERSION` / `-RIPPER-VERSION` / `-PIN` closed the round.
#
# Our lap-5 reply told them "all four of our v1 additions required — yes". That was
# a code-reading claim with no conformance row behind it, exactly as they said.


@pytest.mark.parametrize(
    "field",
    [
        "HANDSHAKE-FROM",
        "HANDSHAKE-APP-VERSION",
        "HANDSHAKE-RIPPER-VERSION",
        "HANDSHAKE-PIN",
    ],
)
def test_C9_a_round_8_file_missing_an_identity_field_refuses(
    hs: ModuleType, field: str
) -> None:
    """C9 — *"a round ≥ 8 file missing any of the four → refuse, naming the field."*

    Swept over all four: a gate enforcing three of four looks identical from
    outside, which is how this survived being claimed as done.
    """
    blockers = hs.close_blockers(_header(**{field: None}))
    assert any(field in b for b in blockers), (
        f"a closing round-8 file with no {field} was not refused: {blockers}"
    )


def test_C9_applies_on_a_mid_round_hold_too(hs: ModuleType) -> None:
    """C9's second half, which their wording is explicit about.

    A `HOLD` lap must still declare who wrote it and which pair produced its
    results — a measurement without provenance is the thing the fields exist for,
    and a mid-round lap is *mostly* what a round consists of.
    """
    text = _header(**{"HANDSHAKE-VERDICT": "HOLD", "HANDSHAKE-FROM": None})
    problems = (
        hs.check_wire_header(Path("round-9.md"), expect_from=None) if False else None
    )
    del problems
    # Checked through the header validator, which is the surface a non-closing lap
    # goes through — `close_blockers` short-circuits on a non-GO verdict by design.
    import tempfile

    path = Path(tempfile.mkdtemp()) / "round-9.md"
    path.write_text(text, encoding="utf-8")
    assert any("HANDSHAKE-FROM" in p for p in hs.check_wire_header(path)), (
        hs.check_wire_header(path)
    )


def test_C10_a_pre_header_round_missing_them_is_allowed(
    hs: ModuleType, tmp_path: Path
) -> None:
    """C10 — *"a round ≤ 7 file missing them → allow; exemption by pinned number."*

    And this is the half that bit us while implementing C9, twice. The exemption was
    first keyed on the round declared **in the header** — a field the exempt files do
    not have — so every closed round in the real record flipped to OPEN. Then
    `close_blockers` was run over them anyway, and reported "no HANDSHAKE-VERDICT
    declared" for files that state their verdict in prose. **A grandfather clause
    defeated by the very absence it exists to permit.**
    """
    for name in ("outbound", "inbound", "verified"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "round-6.md").write_text("x", encoding="utf-8")
    (tmp_path / "verified" / "round-6.md").write_text(
        "**GO on pin `2f950c8`.** Verified.", encoding="utf-8"
    )
    line = hs.round_status(tmp_path)[0]
    assert line.endswith("CLOSED"), (
        "a pre-header round was refused for lacking fields that did not exist when "
        f"it was written: {line}"
    )
    # Floor: the real record must still contain closed pre-header rounds, or this
    # test is asserting a property of an empty set.
    real = [ln for ln in hs.round_status() if ln.endswith("CLOSED")]
    assert len(real) >= 5, f"only {len(real)} closed rounds in the record"


# --- the table itself must not shrink -----------------------------------------


# --- C17 / C18: a test pin is not a pin agreement (§6a) ------------------------
#
# The field exists because our own rules deadlocked: a close needs
# `HANDSHAKE-TESTED`, that evidence only comes from the rig, the rig installs the
# pinned build, and neither side may move the pin while a round is open — so the
# rig forever runs the build *without* the changes under review. Every step is a
# rule both projects hold and together they are unsatisfiable. Splitting "the
# build we agreed on" from "the build we are testing" is the way out.


def test_C17_a_hold_carrying_a_test_pin_is_still_not_a_close(hs: ModuleType) -> None:
    """C17 — *"a file declaring `HANDSHAKE-TEST-PIN` and otherwise complete, but
    verdict `HOLD` → refuse; a test pin is not a release."*

    The floor that makes this mean something: the **same file with the test pin
    removed** must be refused for the same reason. Otherwise this test would pass
    against a gate that refuses every file, and would also pass against one that
    refuses files *because* they carry a test pin — the opposite of §6a, which
    requires a test pin to be permitted alongside a real close.
    """
    with_pin = _header(**{"HANDSHAKE-VERDICT": "HOLD", "HANDSHAKE-TEST-PIN": "dc21958"})
    without = _header(**{"HANDSHAKE-VERDICT": "HOLD"})
    assert hs.close_blockers(with_pin), "a HOLD with a test pin closed the round"
    # Same reason, not a new one: the verdict is what blocks, not the test pin.
    assert hs.close_blockers(with_pin) == hs.close_blockers(without), (
        "the test pin changed why the file was refused — it must be inert on a "
        f"HOLD: {hs.close_blockers(with_pin)} vs {hs.close_blockers(without)}"
    )


def test_C18_a_valid_close_may_carry_a_test_pin_and_is_still_allowed(
    hs: ModuleType,
) -> None:
    """C18 — *"`HANDSHAKE-TEST-PIN` present alongside a valid close → allow, and the
    test pin must not be mistaken for `HANDSHAKE-PIN`."*

    This is the **normal** sequence, not an edge case: the evidence a close cites
    was gathered on the test pin, so a closing file will usually name both. A gate
    that refuses it re-creates the deadlock §6a exists to break.
    """
    text = _header(**{"HANDSHAKE-TEST-PIN": "dc21958"})
    assert hs.close_blockers(text) == [], hs.close_blockers(text)
    # And the two pins stay distinguishable — reading the test pin as the agreement
    # would move the production pin to a build nobody approved.
    fields = hs.wire_fields(text)
    assert fields[hs.TEST_PIN_FIELD] == "dc21958"
    assert fields["HANDSHAKE-PIN"] == "5bc654d"
    assert fields[hs.TEST_PIN_FIELD] != fields["HANDSHAKE-PIN"]


def test_C18_a_test_pin_with_no_agreed_pin_at_all_is_refused(hs: ModuleType) -> None:
    """The half of C18 that is a refusal, and the reason `TEST_PIN_FIELD` is not
    simply ignored as an unknown field.

    A closing file naming *only* the build it tested would move the production pin
    to something never agreed to. Unknown-field tolerance (§3) is what lets a
    proposal ship before the other side implements it; it is not licence to treat a
    field with a stated meaning as noise once you know the meaning.
    """
    text = _header(**{"HANDSHAKE-PIN": None, "HANDSHAKE-TEST-PIN": "dc21958"})
    blockers = hs.close_blockers(text)
    assert any(hs.TEST_PIN_FIELD in b and "HANDSHAKE-PIN" in b for b in blockers), (
        blockers
    )


# --- C19 / C20: what a release CLAIMS, not whether one happens -----------------


def _record_with_one_open_round(root: Path) -> Path:
    """A minimal handshake record whose single round is OPEN, for C19/C20.

    **Why a fixture now, and the previous version of this file said so.** C19 and
    C20 used to run against the *real* record, with a floor asserting a round was
    open so the check could not silently become a property of the empty set. On
    2026-08-07 round 7 closed, that floor fired exactly as designed, and this is
    the "re-point it at a fixture" the message asked for.

    The fixture is deliberately the smallest thing the gate can read: one outbound
    file, one inbound reply, and one verification whose verdict is `**HOLD**`. A
    HOLD is what makes the round open — not the absence of a file — because a
    presence-only check reporting CLOSED is the defect §5 of the shared protocol
    exists to prevent.
    """
    for sub in ("outbound", "inbound", "verified"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    (root / "outbound" / "round-99.md").write_text("sent\n", encoding="utf-8")
    (root / "inbound" / "round-99.md").write_text("returned\n", encoding="utf-8")
    (root / "verified" / "round-99.md").write_text(
        "HANDSHAKE-VERDICT: HOLD\n\n**HOLD on deadbee** — the round is still open.\n",
        encoding="utf-8",
    )
    return root


def _record_with_one_closed_round(root: Path) -> Path:
    """The mirror of :func:`_record_with_one_open_round`: one round, verdict GO.

    Deliberately built the same way and differing only in the verdict, so the
    pair isolates *the verdict* as the thing that opens and closes a round. A
    fixture that also differed in which files exist would let a presence-only
    gate pass both halves.
    """
    for sub in ("outbound", "inbound", "verified"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    (root / "outbound" / "round-99.md").write_text("sent\n", encoding="utf-8")
    # FULL closing headers on both, not just a verdict line: a GO that cannot
    # close is not a close (§5), and `close_blockers` is what enforces it. A
    # fixture carrying only the verdict would assert that the gate says yes to
    # something the gate is right to refuse.
    for sub, sender in (("inbound", "cyanrip-fork"), ("verified", "platterpus")):
        (root / sub / "round-99.md").write_text(
            _header(**{"HANDSHAKE-ROUND": "99", "HANDSHAKE-FROM": sender})
            + "\n**GO on 5bc654d** — verified in both directions.\n",
            encoding="utf-8",
        )
    return root


def test_C19_a_stable_release_is_allowed_with_a_round_open_and_names_it(
    hs: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """C19 as v8 amends it — *"a stable release requested with any round open →
    allow, and print every open round first (§6b, E1); v3 to v7: refuse."*

    Against a **fixture**: the real record's open rounds change with the calendar.
    Allowing is the half that cannot fail, so the PRINTING is asserted: every open
    round named on stderr, and the line saying a release was allowed with one open.
    """
    assert hs.PROTOCOL_VERSION >= 8, "C19's v8 row binds a gate implementing 8"
    root = _record_with_one_open_round(tmp_path / "handshake")
    open_rounds = [ln for ln in hs.round_status(root) if ln.endswith("OPEN")]
    assert open_rounds, "the fixture does not present an open round"
    capsys.readouterr()
    assert hs.main(["--release-gate", "--handshake-dir", str(root)]) == 0
    printed = capsys.readouterr().err
    for line in open_rounds:
        assert line.split(":")[0] in printed, (line, printed)
    assert "release allowed with a round OPEN" in printed, printed


def test_C19_a_stable_release_is_allowed_when_every_round_is_closed(
    hs: ModuleType, tmp_path: Path
) -> None:
    """The companion half: a refusal test alone passes against a gate that
    refuses everything.

    **Moved off the real record, 2026-08-12.** It used to assert *"Platterpus may
    cut a stable release right now"*, which was true when written (round 7 had
    just closed) and is a statement about today rather than about the gate. Round
    8 opened and it failed — correctly reporting reality, and uselessly, because
    the property under test is *the gate can say yes*, not *the project is
    currently releasable*. That is the "a test that asserts today's state is a
    test that fails on progress" shape `round_status` already warns about, and
    the sibling above had already been re-pointed at a fixture for exactly this
    reason.
    """
    root = _record_with_one_closed_round(tmp_path / "handshake")
    assert [ln for ln in hs.round_status(root) if ln.endswith("OPEN")] == []
    assert hs.main(["--release-gate", "--handshake-dir", str(root)]) == 0


def test_C19_the_gate_agrees_with_the_real_record(hs: ModuleType) -> None:
    """What the real record can still be asked, without pinning today's answer.

    Whether Platterpus is releasable changes; that the gate's verdict *matches
    its own status report* does not. Keeping this against the real record means a
    gate that ignored the record entirely — the failure mode both C19 halves
    exist for — still fails here whichever way the project happens to stand.
    """
    lines = hs.round_status()
    open_rounds = [ln for ln in lines if ln.endswith("OPEN")]
    # From v8 the release gate permits either way (§6b, E1); `--status` is the
    # verdict that follows the record, and the two must agree on what is open.
    held = 1 if open_rounds or hs.illegal_transition_blockers(lines) else 0
    assert hs.main(["--status"]) == held, (
        f"the status exit and the status report disagree: open rounds {open_rounds}"
    )
    assert hs.main(["--release-gate"]) == 0


def test_C20_a_prerelease_is_allowed_and_prints_every_open_round(
    hs: ModuleType, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """C20 — *"a pre-release requested with a round open → allow, and print every
    open round first."*

    Both halves matter and only the first is obvious. **Permitting a beta quietly
    would be worse than refusing it**: the whole justification is that a beta
    claims no joint verification, and a claim nobody is shown is not a claim. So
    the gate must both return success *and* name what is open.
    """
    root = _record_with_one_open_round(tmp_path / "handshake")
    assert (
        hs.main(["--release-gate", "--prerelease", "--handshake-dir", str(root)]) == 0
    )
    # **stderr, deliberately.** The gate's warnings go to stderr so that piping its
    # stdout into a release script cannot swallow them, and so they still reach a
    # log when stdout is captured. Asserted on the stream it actually uses rather
    # than changing the gate to suit the test.
    captured = capsys.readouterr()
    printed = captured.err
    for line in [ln for ln in hs.round_status(root) if ln.endswith("OPEN")]:
        round_name = line.split(":")[0]
        assert round_name in printed, (
            f"{round_name} is open and the pre-release gate did not name it: {printed}"
        )
    # Until v8 it also had to say a STABLE release remained blocked. v8 permits
    # both (§6b, E1), so what keeps the output from reading as approval is the
    # line saying the release went ahead WITH a round open, and why that is safe.
    assert "release allowed with a round OPEN" in printed and "FORK_PIN" in printed, (
        printed
    )


# --- the table itself must not shrink -----------------------------------------


def _conformance_row_ids() -> list[str]:
    """The row IDs, read out of the shared protocol file.

    **Derived, not hardcoded.** The previous version of this check looped over
    `range(1, 17)` and skipped two numbers with a comment explaining that the
    fork's indices differed from ours — so it could neither notice a new row nor
    tell which row a given test covered. Stable IDs exist precisely to end that,
    and a coverage check that restates the expected set defeats them again on the
    first row either side adds.
    """
    text = (_REPO_ROOT / "docs" / "handshake-protocol.md").read_text(encoding="utf-8")
    return re.findall(r"^\|\s*(C\d+[a-z]?)\s*\|", text, re.MULTILINE)


def _rows_after_heading(heading_fragment: str) -> list[str]:
    """Row IDs declared *after* a given §8 sub-heading in the shared spec.

    Used to separate rows that bind today from rows the spec itself defers. The
    fragment is matched against the heading text, so the fork can reword the
    heading without breaking us as long as the phrase survives — and if it does
    not, the caller asserts the split parsed rather than silently exempting the
    whole table.
    """
    text = (_REPO_ROOT / "docs" / "handshake-protocol.md").read_text(encoding="utf-8")
    lowered = text.lower()
    at = lowered.find(heading_fragment.lower())
    if at < 0:
        return []
    return re.findall(r"^\|\s*\*{0,2}(C\d+[a-z]?)\*{0,2}\s*\|", text[at:], re.MULTILINE)


#: A §8 heading that defers its rows to a protocol version: *"Rows added in v6 —
#: required once both gates implement 6"*. The version is read off the heading, so a
#: block binds from the version IT names and a new block needs no edit here.
_TIER_HEADING: re.Pattern[str] = re.compile(
    r"^###\s+Rows added in [^\n]{1,40}?required once both gates implement (\d+)\s*$",
    re.MULTILINE,
)


def _version_tiers() -> list[tuple[int, list[str]]]:
    """``(version, rows)`` for every versioned §8 block, in file order.

    **Derived, not listed — round 25, 2026-09-23.** The coverage check below used to
    carry ``[(4, v3/v4 rows), (5, v5 rows)]`` by hand, so the day PROTOCOL v6 landed
    its heading was in no tier and C43-C45 bound at once against a gate that
    implements 5. The fork found and fixed the same shape in their gate the same week
    (``cyanrip@12a85fd``, "a block is in force from the version its heading names").
    It is `docs/testing.md` §5.bo's third lesson arriving one version later: a
    deferral that does not name, in code, the condition that ends it.
    """
    text = (_REPO_ROOT / "docs" / "handshake-protocol.md").read_text(encoding="utf-8")
    heads = list(_TIER_HEADING.finditer(text))
    tiers: list[tuple[int, list[str]]] = []
    for index, head in enumerate(heads):
        end = heads[index + 1].start() if index + 1 < len(heads) else len(text)
        block = text[head.end() : end]
        next_section = re.search(r"^## ", block, re.MULTILINE)
        if next_section is not None:
            block = block[: next_section.start()]
        rows = re.findall(r"^\|\s*\*{0,2}(C\d+[a-z]?)\*{0,2}\s*\|", block, re.MULTILINE)
        tiers.append((int(head.group(1)), rows))
    return tiers


def test_the_version_tiers_are_read_off_the_headings() -> None:
    """The split has to find every versioned block, and each must hold rows."""
    tiers = _version_tiers()
    versions = [version for version, _ in tiers]
    assert versions == sorted(versions) and len(set(versions)) == len(versions), tiers
    assert {4, 5, 6} <= set(versions), (
        f"versioned §8 blocks found for {versions}; the spec carries v3/v4, v5 and "
        "v6 blocks, so the heading pattern has stopped matching one"
    )
    assert all(rows for _, rows in tiers), f"a versioned block parsed empty: {tiers}"
    assert ("C43" in dict(tiers)[6]) and ("C37" in dict(tiers)[5])


def test_every_conformance_row_has_a_test_here(hs: ModuleType) -> None:
    """A floor on the suite, not on the gate.

    A skipped conformance row is a divergence nobody can see. If the shared table
    grows a row, this fails until a test for it exists — which is the only way a
    shared table stays shared.
    """
    ids = _conformance_row_ids()
    # Floor: a table that parsed to nothing would make this pass by finding nothing,
    # which is the failure mode this whole file is about.
    assert len(ids) >= 20, (
        f"only {len(ids)} conformance row ID(s) parsed out of the protocol file — "
        "the table's shape changed and this check is no longer reading it"
    )
    assert len(ids) == len(set(ids)), f"duplicate row IDs in the table: {ids}"
    source = Path(__file__).read_text(encoding="utf-8")

    # WHICH ROWS BIND IS DERIVED FROM THE SPEC'S HEADINGS AND OUR VERSION — the
    # spec's own instruction: *"The split is by heading rather than by a list a test
    # hardcodes, so bumping PROTOCOL_VERSION turns them on with no second edit."*
    #
    # **This test broke that instruction for thirteen rounds.** It exempted every row
    # after the v3 heading as "pending" unconditionally, so when both gates reached 4
    # in round 9, the sixteen v3/v4 rows (C21-C36) stayed exempt — and none of them
    # has a row-named test here to this day. Found 2026-09-22 while bumping to 5, when
    # the same unconditional exemption would have swallowed C37-C42 as well. Now:
    # rows under "required once both gates implement N" bind when PROTOCOL_VERSION
    # reaches N, and the v3/v4 rows that bind without a named test are COUNTED in a
    # ratchet below instead of being invisible.
    tiers = _version_tiers()
    assert len(tiers) >= 3, (
        "a versioned §8 heading no longer parses — if its rows became unconditional, "
        "fix the pattern rather than letting it silently bind or exempt them"
    )
    pending = [
        i for version, rows in tiers if hs.PROTOCOL_VERSION < version for i in rows
    ]
    binding = [i for i in ids if i not in pending]
    # Floor on the split itself: if it ever swallowed the v2 rows the check above
    # would pass by exempting everything, which is the shape this file exists for.
    assert len(binding) >= 20, (
        f"only {len(binding)} binding row(s) after the version split — the split is "
        "reading the table wrong"
    )

    missing = [
        i
        for i in binding
        if f"def test_{i}_" not in source and i not in _KNOWN_DIVERGENCES
    ]
    assert not missing, (
        f"shared protocol §8 rows {', '.join(missing)} have no test in this file — "
        "a conformance row without a test is a divergence nobody can see"
    )


#: Binding conformance rows our gate does NOT implement — **recorded, not hidden.**
#:
#: **A ratchet that may shrink and never grow**, and every entry carries what the
#: divergence is and which direction it fails in. The point is that a row here is
#: *counted*: the alternative is what actually happened to ``C13a``, which was
#: invisible for as long as the row-id pattern was ``C\d+`` — not exempted, not
#: deferred, simply unable to appear in any denominator.
#:
#: **Empty since 2026-09-25**, when the gate learned C13a (``_terminal_at`` in
#: ``scripts/handshake.py``). It had held one entry: C13a, which our ``round_status``
#: diverged from by reading the newest file on each side, so a lap after a close
#: became the round's new state — v2's reopen. It failed CLOSED (every later-lap
#: shape turned the round OPEN and ``--release-gate`` refused), which is the right
#: direction to be wrong in and was still wrong. **The fork's gate still carries it
#: as a known divergence** (``cyanrip@3ad160f:tests/release_gate.py:633``), so on a
#: record with a different verdict after a close the two gates would print different
#: round states; both hold a release, theirs because the round reads OPEN, ours
#: because :func:`illegal_transition_blockers` fails closed until a later round
#: exists. No such lap exists in either record.
_KNOWN_DIVERGENCES: frozenset[str] = frozenset()


def test_every_known_divergence_is_still_real() -> None:
    """A ratchet's exemptions have to expire, or the list becomes folklore.

    If someone implements ``C13a`` and writes ``test_C13a_…``, the row above stops
    being a divergence — and an exemption left behind would go on excusing a test
    that now exists, which is how an allowlist outlives the thing it allowed.

    Same shape as the ``_WORKERS_WITHOUT_CANCEL`` ratchet: the list may shrink,
    never grow, and something has to notice when it should have shrunk.
    """
    source = Path(__file__).read_text(encoding="utf-8")
    stale = sorted(i for i in _KNOWN_DIVERGENCES if f"def test_{i}_" in source)
    assert not stale, (
        f"{stale} are listed as known divergences but now have tests. Remove them "
        "from _KNOWN_DIVERGENCES — an exemption that outlives its subject silently "
        "excuses the next one."
    )
    # FLOOR, so the test cannot pass by the constant having been emptied out from
    # under it without anyone deciding to.
    ids = set(_conformance_row_ids())
    unknown = sorted(_KNOWN_DIVERGENCES - ids)
    assert not unknown, (
        f"{unknown} are listed as divergences from rows the shared table does not "
        "have. Either the table changed or this constant is naming nothing."
    )


def test_no_test_here_claims_a_row_the_table_does_not_have() -> None:
    """The converse, which the old check had no way to state.

    A test named for a row that no longer exists is a coverage claim about
    nothing — and it is how our own file ended up with two different tests both
    called `test_row9_`, one for "unrecognised verdict" and one for the round-8
    identity fields. Either could have been deleted and the coverage check would
    have stayed green.
    """
    ids = set(_conformance_row_ids())
    source = Path(__file__).read_text(encoding="utf-8")
    claimed = set(re.findall(r"^def test_(C\d+[a-z]?)_", source, re.MULTILINE))
    unknown = sorted(claimed - ids)
    assert not unknown, (
        f"test(s) here claim row(s) {', '.join(unknown)}, which the shared table "
        "does not define"
    )


# --- the table GREW and this file did not notice -----------------------------------

#: Conformance rows this file names today. **A ratchet: it may only grow.**
#:
#: **Found 2026-09-13, and the fork found the symptom first.** Their round-18
#: status ran their own self-found checks against our public tree and reported
#: that `HANDSHAKE-OVERRIDE` appears in `docs/handshake-protocol.md` and in **zero**
#: `.py` files here — so C31 (refuse an override missing `-BY`/`-WHY`) and C32
#: (honour it, and print it whenever the round's state is printed) are unimplemented
#: and untested. Verified here rather than accepted: 0 references in any `.py`.
#:
#: **The disease is larger than that row.** This file's docstring says
#: *"`PROTOCOL.md` §8 is a 14-row table… one test per row"*. The shared table now
#: has **36** rows. It grew and the promise did not, which is `CLAUDE.md`'s
#: *does this document promise completeness? then it needs a sweep, not a comment*
#: — decaying invisibly, because a map is only ever wrong by omission.
#:
#: This constant is not the fix. It is the **counter** that makes the gap visible
#: and stops it widening silently while the real work is queued in `TASKS.md`.
#: A conformance row id. **`[a-z]?` is load-bearing and was missing.**
#:
#: The table has one suffixed row, `C13a`, and `C\d+` cannot match it. The fork
#: found this in their round-18 lap 3 §4a, in the ratchet below, one day after it
#: was written — and their own coverage counter has the identical blind spot
#: (`\bC[0-9]+\b`). Same defect, both projects, independently.
#:
#: **Why invisible beats uncovered.** A row the DENOMINATOR cannot include can
#: never be reported as missing: the check would print full coverage while one row
#: had no test at all. That is `CLAUDE.md`'s *can this check be satisfied by
#: finding nothing?* applied to a set rather than a count.
_ROW_ID: str = r"^\| (C\d+[a-z]?) "

#: The same widening on the other side of the comparison. A test that NAMES `C13a`
#: must be counted as covering it; with `\bC\d+\b` the mention would be read as
#: `C13` and the real row would stay uncounted — a false positive and a false
#: negative from one pattern.
_NAMED_ID: str = r"(?<![A-Za-z0-9])C\d+[a-z]?(?![A-Za-z0-9])"

#: **Every row the table has, since 2026-12-24** (TASKS R158 wrote the last fourteen).
_ROWS_NAMED_HERE: frozenset[str] = frozenset({f"C{n}" for n in range(1, 52)} | {"C13a"})

#: **What this counted until 2026-12-24, kept because the first two numbers were wrong.**
#: A row counts when a ``test_`` function NAMES it — in its name, docstring or body.
#: That is an UPPER BOUND on behavioural coverage: C13a, C31 and C32 appear only
#: inside assertion messages, so **20 rows have a dedicated ``def test_C<N>_``
#: function and three more are references**.
#:
#: **The honest reading: 23 of 37 named, 14 uncovered — and the 14 are contiguous.**
#: They are C21–C30 and C33–C36, every one of them a row added in v3/v4. That is a
#: far more actionable statement than a bare count, and it only became visible once
#: the pattern could see the tests.
#:
#: **Two wrong numbers preceded it, both published, both from a regex that could not
#: see its subject.** ``C\d+`` reported 36 rows and 6 named (it cannot match
#: ``C13a``); widening it to ``\bC\d+[a-z]?\b`` reported 37 and 9 — still wrong,
#: because ``\b`` does not fire between ``C1`` and the underscore in
#: ``test_C1_the_wire_header``: **``_`` is a word character**, so every one of the
#: twenty rows with a dedicated test was invisible to the check counting them. The
#: fix for a blind spot was written with a different blind spot, and its own comment
#: claimed *"the blind spot cannot return."*
#:
#: Hence ``_NAMED_ID``'s explicit alphanumeric boundaries rather than ``\b``, and
#: hence ``test_no_narrow_row_id_pattern_survives_anywhere_in_this_file``: the sweep
#: is the fix, because this file had **four** places that derive a row id and the
#: first repair reached one of them.


def _rows_named_by_tests() -> set[str]:
    """Row ids named inside a TEST, never in surrounding prose.

    **A scan over the whole file counts comments, which makes the ratchet
    satisfiable by writing ABOUT a row instead of testing it.** Measured
    immediately: widening the id pattern to catch `C13a` took apparent coverage
    from 6 to 10, and all four new ids were ones mentioned in the comment
    explaining the widening. The number went up because prose was added.

    That is `CLAUDE.md`'s *where a check matches on a label, make it also require
    the subject* — the label answers *did they name it*, the body answers *did they
    write it*, and only the pair is a check. So this walks the AST and reads only
    functions whose name starts with `test_`: their names, docstrings and bodies,
    and no module-level comment.
    """
    source = (_REPO_ROOT / "tests" / "test_handshake_conformance.py").read_text(
        encoding="utf-8"
    )
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            found |= set(re.findall(_NAMED_ID, node.name))
            found |= set(
                re.findall(_NAMED_ID, ast.get_source_segment(source, node) or "")
            )
    return found


def test_the_conformance_table_has_not_outgrown_this_file_any_further() -> None:
    """The sweep this file's own completeness claim always needed.

    Derives the row set from the shared protocol rather than from a list here, so
    a row added by either project is counted the round it lands. Asserts two
    things and neither can be satisfied by finding nothing:

    1. the protocol still parses to a substantial table (floor), and
    2. every row this file claims to name is still in the protocol, and
    3. the covered set has not SHRUNK.

    It deliberately does **not** assert full coverage, because that would fail
    today and a red suite is not a record — the shortfall is itemised in
    `TASKS.md` instead, with this counter stopping it growing.
    """
    proto = (_REPO_ROOT / "docs" / "handshake-protocol.md").read_text(encoding="utf-8")
    rows = set(re.findall(_ROW_ID, proto, re.M))
    assert len(rows) >= 30, (
        f"the protocol parses to {len(rows)} conformance row(s); it had 37 on "
        "2026-09-13, so either the table shrank or this parser stopped matching — "
        "and a coverage check over an empty table passes by not looking"
    )
    # THE ROW THE FIRST VERSION OF THIS TEST COULD NOT SEE. Pinned by id, because
    # a suffixed row is invisible to `C\d+` and invisible is worse than uncovered:
    # a denominator that cannot include it reports FULL coverage while it has none.
    assert "C13a" in rows, (
        "the row-id pattern no longer matches C13a. It is the only suffixed row in "
        "the table and the one both projects' counters missed — ours counted 36 "
        "where there are 37, and the fork's own `\\bC[0-9]+\\b` cannot match it "
        "either. If the suffix convention changed, widen _ROW_ID rather than "
        "dropping this assertion."
    )
    named = _rows_named_by_tests()
    stale = _ROWS_NAMED_HERE - rows
    assert not stale, (
        f"this file names conformance row(s) {sorted(stale)} that the protocol no "
        "longer defines — the shared table changed under us"
    )
    covered = rows & named
    assert len(covered) >= len(_ROWS_NAMED_HERE), (
        f"conformance coverage SHRANK: {len(covered)} of {len(rows)} rows NAMED "
        "by a test (an upper bound on real coverage), "
        f"was {len(_ROWS_NAMED_HERE)}. This ratchet may only grow. The "
        f"{len(rows) - len(covered)} uncovered rows are itemised in TASKS.md; "
        "C31/C32 (operator override) are the two the fork found for us."
    )


def test_no_narrow_row_id_pattern_survives_anywhere_in_this_file() -> None:
    """A sweep, because fixing this one site at a time is how it got to four.

    **The incident.** The shared table has one suffixed row, ``C13a``. This file
    derived a row id in **four** places; the fork found the first one, it was
    widened, and its comment said *"so the blind spot cannot return."* The other
    three were still ``C\\d+`` the next day — including
    ``_conformance_row_ids()``, which is what most of the tests here actually call,
    so the repair had reached the ratchet and not the checks.

    That is this repo's own rule twice over: *enforce a rule across the codebase,
    not at the place it was learned*, and *a comment where a check belongs is not a
    fix.* So this greps the file for the narrow form rather than trusting that
    every site was found — the next one gets caught the moment it is written.

    **Scoped to row-id extraction, not to the characters.** A bare ``C\\d+`` inside
    a prose comment ABOUT the defect is not a defect, so the sweep looks only at
    lines that also carry a regex delimiter and a capture, which is what an
    extraction site looks like.
    """
    source = (_REPO_ROOT / "tests" / "test_handshake_conformance.py").read_text(
        encoding="utf-8"
    )
    offenders: list[str] = []
    for number, line in enumerate(source.splitlines(), start=1):
        if (
            "re.findall" not in line
            and "re.compile" not in line
            and "re.match" not in line
        ):
            continue
        # `C\d+` NOT followed by the `[a-z]?` that admits a suffixed row.
        if re.search(r"C\\d\+(?!\[a-z\]\?)", line):
            offenders.append(f"  line {number}: {line.strip()}")

    assert not offenders, (
        "a row-id pattern here is still `C\\d+`, which cannot match `C13a` — the "
        "one suffixed row in the shared table:\n"
        + "\n".join(offenders)
        + "\n\nUse `C\\d+[a-z]?`. A row the denominator cannot include can never be "
        "reported as uncovered, so a narrow pattern prints FULL coverage while a "
        "row has none. This sweep exists because the first repair reached one of "
        "four extraction sites and its comment said the blind spot could not return."
    )

    # FLOOR. The sweep above passes trivially if it is scanning nothing, which is
    # the failure `CLAUDE.md` names as *can this check be satisfied by finding
    # nothing?* — asked, here, of a check written to fix a check.
    widened = len(re.findall(r"C\\d\+\[a-z\]\?", source))
    assert widened >= 3, (
        f"only {widened} widened row-id pattern(s) found in this file; there were "
        "4 extraction sites plus their comments on 2026-09-13. Either they were "
        "removed or this sweep has stopped matching — and a sweep that matches "
        "nothing reports a clean file."
    )


# --- v10 (§18): the gate implements 10 and still reads 9 -----------------------------


def test_the_gate_implements_15_and_still_reads_the_laps_that_declare_14_to_9(
    hs: ModuleType,
) -> None:
    """v10 §18: neither gate implements 10 until the shared file is byte-identical
    in both trees, which it is (the fork's round 42 lap 1 hashes it, `a8496960…`),
    and v10 adds no field and no row, so implementing it is the version step alone.
    **Pinned, not derived**: the C15 tests derive from `PROTOCOL_VERSION`, so they
    pass with the gate one behind until a lap declares 10; this fails with the gate
    at 9. Round 41's laps and the fork's round 42 lap 1 declare 9 and stay readable;
    11, which no shared file defines, is refused."""
    # v11 §19 (2026-11-30): the shared file is byte-identical in both trees and v11
    # governs from round 44, so the gate implements 11; 10 and 9 stay readable, and
    # 12, which no shared file defined until 2026-12-05 and which this gate does
    # not implement until round 45 (v12 §20), is refused.
    # v12 §20 (2026-12-08, round 45): the gate implements 12, with C50 and C51
    # built (`_step_five`); 11, 10 and 9 stay readable, and 13, which no shared
    # file defines, is refused.
    # v13 §21 (2026-12-16, round 46): two names corrected and nothing else, the
    # file byte-identical in both trees, the fork's lap 1 S26 saying their gate
    # implements it, so ours does; 12 to 9 stay readable, and 14, which no shared
    # file defined until 2026-12-26, was refused.
    # v14 §22 (2026-12-27, round 48): the file is byte-identical in both trees (the
    # fork's `14753562`), C52 and C53 are built (`two_builds_problem`), and the fork's
    # lap 1 S2 says their gate implements it, so ours does; 13 to 9 stay readable, and
    # 15, which the fork's tree did not hold until 2026-12-29, was refused.
    # v15 §23 (2026-12-29, after round 48): the file is byte-identical in both trees
    # (the fork's `df5318a2`), C54 is built (`_unplaced_source`), and their gate
    # implements it, so ours does; 14 to 9 stay readable, and 16, which no shared file
    # defines, is refused.
    assert hs.PROTOCOL_VERSION == 15
    for version in (9, 10, 11, 12, 13, 14, 15):
        assert hs.protocol_refusal(_header(**{"HANDSHAKE-PROTOCOL": str(version)})) is (
            None
        ), version
    assert hs.protocol_refusal(_header(**{"HANDSHAKE-PROTOCOL": "16"})) is not None
    # The shared file is v11 from 2026-11-30 (`31057b3c…`, landed from the fork's
    # `ed95bf2d`, their round 43 lap 5 S3), and the gate stays at 10 until round 44
    # by v11 §19: round 43 closes under v10. It was v10, `a8496960…`, until then.
    # The shared file is v12 from 2026-12-05 (`091e3863…`, landed from the fork's
    # `5fe8b803`, their round 44 lap 7 S4), and the gate stays at 11 by v12 §20:
    # round 44 closes under v11, and C50 and C51 are built in round 45. 12 is
    # still refused above until then.
    shared = hs.PROTOCOL_SPEC.read_bytes()
    # The shared file is v13 from 2026-12-09 (`130557b9…`, landed byte for byte
    # from the fork's `0d31782c`, their round 45 lap 7 S5), and the gate stays at
    # 12 by v13 §21: round 45 closes under v12, and v13 governs from round 46,
    # when the gate implements 13 (above).
    # The shared file is v14 from 2026-12-26 (`3b11ae1d…`, landed byte for byte from
    # the draft both sides accepted by hash, their round 47 lap 5 S10), and the gate
    # stayed at 13 by v14 §22 until the fork's tree held it too, from their round 48
    # lap 1. C52 and C53 had been refused for every round from 47 meanwhile.
    # The shared file is v15 from 2026-12-29 (`abcbc105…`, landed byte for byte from
    # the draft both sides accepted by hash, our round 48 lap 8 S14 and their lap 9),
    # after round 48 closed, and the gate stayed at 14 by v15 §23 and §8's own words
    # until the fork's tree held it too, later that day. C54 is asked of a lap that
    # declares 15.
    assert hashlib.sha256(shared).hexdigest().startswith("abcbc105")
    # The fork's opening lap of round 42, as filed, passes the gate's version check
    # and declares 9, and stays readable. Since the fork's lap 3 declared 10 and
    # our lap 4 does (our lap 2 S6), DECLARED_PROTOCOL is 10.
    opener = _REPO_ROOT / "docs" / "handshake" / "inbound" / "round-42-lap-01.md"
    text = opener.read_text(encoding="utf-8")
    assert hs.declared_protocol(text) == 9
    assert hs.protocol_refusal(text) is None
    third = _REPO_ROOT / "docs" / "handshake" / "inbound" / "round-42-lap-03.md"
    assert hs.declared_protocol(third.read_text(encoding="utf-8")) == 10
    # Round 44 (2026-12-02): our lap 2 S3 said our gate implements 11, the fork's
    # lap 3 declares 11 (its S7), so our lap 4 declares 11 and DECLARED_PROTOCOL is
    # 11; round 42's laps, declaring 9 and 10, stay readable above.
    fork_r44 = _REPO_ROOT / "docs" / "handshake" / "inbound" / "round-44-lap-03.md"
    assert hs.declared_protocol(fork_r44.read_text(encoding="utf-8")) == 11
    # Round 45 (2026-12-08): our lap 2 S4 said our gate implements 12, the fork's
    # lap 3 declares 12 (its S3), so our lap 4 declares 12 and DECLARED_PROTOCOL
    # is 12; every lap declaring 11 stays readable.
    fork_r45 = _REPO_ROOT / "docs" / "handshake" / "inbound" / "round-45-lap-03.md"
    assert hs.declared_protocol(fork_r45.read_text(encoding="utf-8")) == 12
    # Round 46 (2026-12-16): our lap 2 S17 said our gate implements 13, the fork's
    # lap 3 declares 13 (its S16), so our lap 4 declares 13 and DECLARED_PROTOCOL
    # is 13; every lap declaring 12 stays readable.
    fork_r46 = _REPO_ROOT / "docs" / "handshake" / "inbound" / "round-46-lap-03.md"
    assert hs.declared_protocol(fork_r46.read_text(encoding="utf-8")) == 13
    # Round 48 (2026-12-27): the fork's lap 1 S2 says their gate implements 14 and
    # declares 13; our lap 2 S4 says ours does and declares 13 (v14 §22); their lap 3
    # is the first to declare 14, so our lap 4 declares 14 and DECLARED_PROTOCOL is
    # 14. Every lap declaring 13 stays readable.
    inbound = _REPO_ROOT / "docs" / "handshake" / "inbound"
    for lap, version in (("01", 13), ("03", 14)):
        filed = (inbound / f"round-48-lap-{lap}.md").read_text(encoding="utf-8")
        assert hs.declared_protocol(filed) == version
    assert hs.DECLARED_PROTOCOL == 14
    assert hs.protocol_to_declare(48) == 14


# --- C52-C53: protocol v14 (§5, one build in both closing laps) -----------------


def _two_gos(hs: ModuleType, root: Path, *, their_pin: str | None) -> list[str]:
    """`--status`'s lines for round 60 closed by two `GO`s, their pin set as given."""
    _one, _ours, theirs = _round_that_closes(hs, root)
    text = theirs.read_text(encoding="utf-8")
    line = "HANDSHAKE-PIN: 5bc654d\n"
    assert text.count(line) == 1, "the stand-in's pin line moved"
    theirs.write_text(text.replace(line, their_pin or ""), encoding="utf-8")
    return list(hs.round_status(root))


def test_C52_two_closing_laps_naming_two_builds_are_refused(
    hs: ModuleType, tmp_path: Path
) -> None:
    """C52 — *"both sides' closing laps declare `GO`, and their `HANDSHAKE-PIN`
    values name two builds, neither hash beginning with the other → refuse, naming
    both builds and both files (§5)."* The control is the same record with the one
    build written in full, which closes."""
    full = "HANDSHAKE-PIN: 5bc654d" + "0" * 33 + "\n"
    one = _two_gos(hs, tmp_path / "one", their_pin=full)
    assert _status_line(one, 60).endswith("CLOSED"), one
    lines = _two_gos(hs, tmp_path / "two", their_pin="HANDSHAKE-PIN: abc1234\n")
    assert _status_line(lines, 60).endswith("OPEN"), lines
    named = [ln for ln in lines if "on two builds" in ln]
    assert len(named) == 1, lines
    for part in ("5bc654d", "abc1234", "round-60-lap-02.md", "round-60-lap-03.md"):
        assert part in named[0], named


def test_C53_a_closing_pin_that_cannot_be_compared_is_refused(
    hs: ModuleType, tmp_path: Path
) -> None:
    """C53 — *"both sides' closing laps declare `GO`, and either lap's
    `HANDSHAKE-PIN` is absent, declared twice or not a hash, so the two cannot be
    compared → refuse, naming the lap (§5)."*"""
    cases: dict[str, str | None] = {
        "absent": None,
        "twice": "HANDSHAKE-PIN: 5bc654d\nHANDSHAKE-PIN: abc1234\n",
        "words": "HANDSHAKE-PIN: the build under test\n",
    }
    for name, their_pin in cases.items():
        lines = _two_gos(hs, tmp_path / name, their_pin=their_pin)
        assert _status_line(lines, 60).endswith("OPEN"), (name, lines)
        assert any(
            "round-60-lap-03.md declares no one HANDSHAKE-PIN" in ln for ln in lines
        ), (name, lines)


# --- C54: protocol v15 (§5b step 5, a closing lap names the lap it answers) ------


@pytest.mark.parametrize("side", ["ours", "theirs"])
@pytest.mark.parametrize(
    "source",
    [
        None,
        "none — no lap of yours exists yet",
        "your closing file",
        "round-99-lap-08.md",
    ],
)
def test_C54_a_closing_lap_that_names_no_lap_it_answers_closes_nothing(
    hs: ModuleType, tmp_path: Path, side: str, source: str | None
) -> None:
    """C54 — *"a closing lap, of either side, whose HANDSHAKE-PEER-VERDICT-SOURCE names
    no lap of the other side that the gate can place → refuse, naming the lap and the
    value it gave (§5b step 5)."* The controls: the same record with both sources good
    resolves, and a lap that declares 14 is read as v14 reads it, whatever we say of 15."""

    def resolved(name: str, protocol: int, wrong: str | None) -> tuple[str, ...]:
        good = {
            "ours": "round-99-lap-01.md at cyanrip@abc1234",
            "theirs": "round-99-lap-02.md at platterpus@def5678",
        }
        field, declared = hs.PEER_VERDICT_SOURCE_FIELD, "HANDSHAKE-PROTOCOL"
        shown = {**good, side: wrong} if name != "good" else good
        opened = {"HANDSHAKE-VERDICT": "OPEN", "HANDSHAKE-PEER-VERDICT": "OPEN"}
        root = _v12_world(
            hs,
            tmp_path / name,
            [
                ("inbound", 1, {**opened, declared: str(protocol)}),
                (
                    "outbound",
                    2,
                    {
                        "HANDSHAKE-PEER-VERDICT": "OPEN",
                        field: shown["ours"],
                        declared: str(protocol),
                    },
                ),
                ("inbound", 3, {field: shown["theirs"], declared: str(protocol)}),
            ],
        )
        answer = hs.resolve_peer_verdict(
            root / "outbound" / "round-99-lap-02.md",
            sorted((root / "inbound").glob("*.md")),
            peer_from="cyanrip-fork",
            round_num=99,
            own_files=sorted((root / "outbound").glob("*.md")),
            own_from="platterpus",
        )
        return tuple(answer.blockers)

    from_v15 = hs.SOURCE_PLACED_FROM_PROTOCOL
    assert from_v15 == 15 and resolved("good", from_v15, None) == ()
    (blocker,) = resolved("wrong", from_v15, source)
    lap = (
        "outbound/round-99-lap-02.md"
        if side == "ours"
        else "inbound/round-99-lap-03.md"
    )
    assert "row C54" in blocker and blocker.startswith(lap), blocker
    assert (source or "is absent") in blocker, blocker
    assert not [b for b in resolved("v14", 14, source) if "C54" in b]


def test_C54_leaves_an_open_lap_to_its_verdict(hs: ModuleType, tmp_path: Path) -> None:
    """Their lap 1 opens a round and honestly answers nothing: it is refused for its
    verdict alone, and not for a source it cannot have."""
    lap = tmp_path / "round-99-lap-01.md"
    shape = {
        "HANDSHAKE-PROTOCOL": "15",
        hs.PEER_VERDICT_SOURCE_FIELD: "none — the round opens here",
    }
    lap.write_text(
        _v12_lap(hs, "cyanrip-fork", 1, **shape, **{"HANDSHAKE-VERDICT": "OPEN"}),
        encoding="utf-8",
    )
    assert hs._unplaced_source(lap, set()) is None
    lap.write_text(_v12_lap(hs, "cyanrip-fork", 1, **shape), encoding="utf-8")
    assert "row C54" in hs._unplaced_source(lap, set())


# --- C50-C51: protocol v12 (§5b step 5) ----------------------------------------


def _v12_lap(hs: ModuleType, sender: str, lap: int, **overrides: str | None) -> str:
    """A complete closing header declaring v12, for round 99."""
    return _v5_lap(
        hs,
        sender,
        lap,
        **{"HANDSHAKE-PROTOCOL": str(hs.STEP_FIVE_FROM_PROTOCOL), **overrides},
    )


def _v12_world(
    hs: ModuleType, root: Path, laps: list[tuple[str, int, dict[str, str | None]]]
) -> Path:
    """`_v5_world`, with every lap declaring 12."""
    for sub in ("outbound", "inbound", "verified"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    for direction, lap, overrides in laps:
        sender = "cyanrip-fork" if direction == "inbound" else "platterpus"
        (root / direction / f"round-99-lap-{lap:02d}.md").write_text(
            _v12_lap(hs, sender, lap, **overrides), encoding="utf-8"
        )
    return root


def _they_close_on_our_go(
    hs: ModuleType, root: Path, *, transcribed: str, source: str
) -> Path:
    """Their lap 1 OPEN, our lap 2 GO, their lap 3 GO transcribing our verdict as
    ``transcribed`` from ``source``."""
    return _v12_world(
        hs,
        root,
        [
            (
                "inbound",
                1,
                {"HANDSHAKE-VERDICT": "OPEN", "HANDSHAKE-PEER-VERDICT": "OPEN"},
            ),
            (
                "outbound",
                2,
                {
                    "HANDSHAKE-PEER-VERDICT": "OPEN",
                    hs.PEER_VERDICT_SOURCE_FIELD: "round-99-lap-01.md at cyanrip@abc1234",
                },
            ),
            (
                "inbound",
                3,
                {
                    "HANDSHAKE-PEER-VERDICT": transcribed,
                    hs.PEER_VERDICT_SOURCE_FIELD: source,
                },
            ),
        ],
    )


def test_C50_the_peers_transcription_of_our_verdict_must_match_our_lap(
    hs: ModuleType, tmp_path: Path
) -> None:
    """C50 — *"the §5b candidate lap's own HANDSHAKE-PEER-VERDICT-SOURCE names a lap
    of the gate's own side, and the candidate's HANDSHAKE-PEER-VERDICT disagrees with
    that lap's HANDSHAKE-VERDICT → refuse, naming both values and both files (§5b
    step 5), including where step 3 would close on the candidate."* Our close of
    lap 2 rests, under step 3, on their newer lap 3; their lap 3 says we said HOLD
    where our lap 2 says GO."""
    root = _they_close_on_our_go(
        hs,
        tmp_path / "hs",
        transcribed="HOLD",
        source="round-99-lap-02.md at platterpus@def5678",
    )
    resolution = hs.resolve_peer_verdict(
        root / "outbound" / "round-99-lap-02.md",
        sorted((root / "inbound").glob("*.md")),
        peer_from="cyanrip-fork",
        round_num=99,
        own_files=sorted((root / "outbound").glob("*.md")),
        own_from="platterpus",
    )
    assert resolution.superseded, "the case is step 3's: a newer peer lap"
    c50 = [b for b in resolution.blockers if "row C50" in b]
    assert c50, resolution
    assert "HANDSHAKE-PEER-VERDICT: HOLD" in c50[0]
    assert "HANDSHAKE-VERDICT: GO" in c50[0]
    assert "inbound/round-99-lap-03.md" in c50[0]
    assert "outbound/round-99-lap-02.md" in c50[0]
    # And on the gate path: `round_status` prints the refusal among its blockers.
    assert any("row C50" in ln for ln in hs.round_status(root))


def test_C50_an_agreeing_transcription_closes_and_a_v11_file_is_not_graded(
    hs: ModuleType, tmp_path: Path
) -> None:
    """The control that makes C50 mean something: the same record with their lap 3
    transcribing our GO closes; and step 5 is not applied to a closing file that
    declares 11 (§8: a gate implementing 11 must not be failed for missing it)."""
    agree = _they_close_on_our_go(
        hs,
        tmp_path / "agree",
        transcribed="GO",
        source="round-99-lap-02.md at platterpus@def5678",
    )
    agreed = hs.resolve_peer_verdict(
        agree / "outbound" / "round-99-lap-02.md",
        sorted((agree / "inbound").glob("*.md")),
        peer_from="cyanrip-fork",
        round_num=99,
        own_files=sorted((agree / "outbound").glob("*.md")),
        own_from="platterpus",
    )
    assert agreed.verdict == "GO" and agreed.blockers == (), agreed
    assert not any("row C51" in n for n in agreed.notes), "the lap was placed"

    older = _they_close_on_our_go(
        hs,
        tmp_path / "v11",
        transcribed="HOLD",
        source="round-99-lap-02.md at platterpus@def5678",
    )
    ours = older / "outbound" / "round-99-lap-02.md"
    ours.write_text(
        ours.read_text(encoding="utf-8").replace(
            f"HANDSHAKE-PROTOCOL: {hs.STEP_FIVE_FROM_PROTOCOL}",
            f"HANDSHAKE-PROTOCOL: {hs.STEP_FIVE_FROM_PROTOCOL - 1}",
        ),
        encoding="utf-8",
    )
    resolution = hs.resolve_peer_verdict(
        ours,
        sorted((older / "inbound").glob("*.md")),
        peer_from="cyanrip-fork",
        round_num=99,
        own_files=sorted((older / "outbound").glob("*.md")),
        own_from="platterpus",
    )
    assert not [b for b in resolution.blockers if "row C50" in b], resolution


def test_C51_a_source_naming_no_lap_of_ours_is_unchecked_and_said_so(
    hs: ModuleType, tmp_path: Path
) -> None:
    """C51 — *"the candidate lap's own HANDSHAKE-PEER-VERDICT-SOURCE names no lap of
    the gate's own side that the gate can place → step 5 does not refuse; the gate
    prints that the peer's transcription of its verdict was not checked."*"""
    root = _they_close_on_our_go(
        hs,
        tmp_path / "hs",
        transcribed="HOLD",
        source="round-99-lap-07.md at platterpus@def5678",
    )
    resolution = hs.resolve_peer_verdict(
        root / "outbound" / "round-99-lap-02.md",
        sorted((root / "inbound").glob("*.md")),
        peer_from="cyanrip-fork",
        round_num=99,
        own_files=sorted((root / "outbound").glob("*.md")),
        own_from="platterpus",
    )
    assert not [b for b in resolution.blockers if "row C50" in b], resolution
    c51 = [n for n in resolution.notes if "row C51" in n]
    assert c51 and "was not checked" in c51[0], resolution.notes
