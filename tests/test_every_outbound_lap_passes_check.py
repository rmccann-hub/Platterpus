"""Every outbound lap of ours must pass our own ``handshake.py --check``.

**Why this exists (TASKS R199, 2026-11-25).** Our round 42 lap 4 merged to
``main`` held three times (#518, #522, #523) without its ``Confirmations``
heading or the pin-policy roll sentence, and ``--check`` found both only after
the announce. Nothing ran the outbound check on a held lap until the release, so
a lap of ours was held to the protocol only when someone remembered to run it.
This sweep runs it on every lap under ``docs/handshake/outbound/``, held or
sent, from the lap's first commit. It mirrors
``tests/test_every_inbound_lap_passes_check.py``, which does the same for the
fork's laps, and calls the same function ``--check`` routes an outbound file to
(``handshake.check_outbound_paths``).

**The historical refusals are pinned by the sha256 of their bytes.** Measured
2026-12-09: 126 outbound laps, 111 pass, and the 15 below are refused. Each is a
lap already sent, and a sent lap is never edited (protocol §4a), so the refusal
is recorded rather than repaired. An entry is excused only while its bytes are
unchanged and ``--check`` still refuses it; the set may shrink and never grow,
because a new refusal is a lap of ours the checker rejects, which is exactly what
this file exists to catch.
"""

from __future__ import annotations

import hashlib
import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import Final

import pytest

_REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
_SCRIPT: Final[Path] = _REPO_ROOT / "scripts" / "handshake.py"
_OUTBOUND: Final[Path] = _REPO_ROOT / "docs" / "handshake" / "outbound"

#: Sent laps ``--check`` refuses today, each pinned by (sha256, why). The reasons
#: are what the checker says, grouped; the laps are not edited (§4a).
_HEADINGS: Final[str] = (
    "refused for a heading the outbound spec now requires (Corrections, "
    "Confirmations or Explicitly not asking); sent before this sweep existed"
)
_OPENER: Final[str] = (
    "HANDSHAKE-NEXT-LAP hands the next round's opening to either side, which "
    "§1a's opener check (TASKS R171) now refuses; sent before that check"
)
_HISTORICAL_REFUSALS: Final[dict[str, tuple[str, str]]] = {
    "round-08-lap-02.md": (
        "e4406ff1baca686d70d5cb38c20e0a3bf56d405ff5a3e3ab74cd33f2d2fe21c5",
        _HEADINGS,
    ),
    "round-14-lap-02.md": (
        "25b187c969f449c143c2f867f8f95da82da60d1bf82391d6649eace0786b288b",
        _HEADINGS,
    ),
    "round-14-lap-06.md": (
        "5f9bda218273fdda4cb9d6cd4d28ae1f04f5cd86301500ed3738dcffc5ded01e",
        _HEADINGS,
    ),
    "round-14-lap-08.md": (
        "8bfef77d61c956dfa30b07f5279082e0d95353cd563609ce93144a662f8eb98b",
        _HEADINGS,
    ),
    "round-14-lap-10.md": (
        "96c5546864c6e749d9eafe006405dffece2441be940a6cd7bc8d4a24da063525",
        _HEADINGS,
    ),
    "round-14-lap-12.md": (
        "e7343272f72caf81f2a0fc3183eb8f75bd0c58403e9c62ffff609c2d5de393cd",
        _HEADINGS,
    ),
    "round-14-lap-13.md": (
        "eecafaf7057e5c5594994207eab95a3e93e947d05767dbfe3905c24549e5e1d7",
        _HEADINGS,
    ),
    "round-14-lap-16.md": (
        "de58b0dce37bdd35e8eb254a6300d9ce37fa2e438f9e0915f26b1fb74b345319",
        _HEADINGS,
    ),
    "round-20-lap-02.md": (
        "84fb47ab6b160ed0181b65db7b0e602273f7740dec7a353aa1908a1588442ca6",
        _HEADINGS,
    ),
    "round-27-lap-03.md": (
        "f4af4c8caeafd582f31395487f48b1e768f683fa69f61538db0a3db970032f58",
        _HEADINGS,
    ),
    "round-29-lap-04.md": (
        "67c4167d4ed0e7ac71b673f97f0777f9a4743b455929fbecc45942dfe62aac8c",
        _OPENER,
    ),
    "round-30-lap-04.md": (
        "5db48a297957db5244b33566869713f72f1741188fb68ac87b67e2ad918232e6",
        _HEADINGS,
    ),
    "round-30-lap-06.md": (
        "c5669248128ba75d24d9853cafa062bdc7015e09e93cc781dbb86df99869983d",
        _HEADINGS,
    ),
    "round-32-lap-04.md": (
        "93a085f123b9867ede857bf814f789b1cc17169f936a48f23e178235eec4b4be",
        "declares HANDSHAKE-PROTOCOL 7 after round 32 lap 3 declared 8, which "
        "row C29 refuses (a lap may not under-declare the rules it is read by)",
    ),
    "round-40-lap-04.md": (
        "bf0ecbb096f01d33e8fc195e5bfb04ca7487a9b555eb1d06f814b0e565c7fdf4",
        _OPENER,
    ),
}


@pytest.fixture(scope="module")
def hs() -> ModuleType:
    spec = importlib.util.spec_from_file_location("handshake_outbound_sweep", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["handshake_outbound_sweep"] = module
    spec.loader.exec_module(module)
    return module


def _laps(directory: Path) -> list[Path]:
    return sorted(directory.glob("round-*-lap-*.md"))


def _refused(hs: ModuleType, directory: Path) -> dict[str, list[str]]:
    """Every outbound lap in ``directory`` that ``--check`` refuses, with why."""
    return {
        path.name: problems
        for path in _laps(directory)
        if (problems := hs.check_outbound_paths(path))
    }


def _is_pinned(name: str) -> bool:
    """Whether ``name`` is a pinned historical refusal with its bytes unchanged."""
    pinned = _HISTORICAL_REFUSALS.get(name)
    if pinned is None:
        return False
    actual = hashlib.sha256((_OUTBOUND / name).read_bytes()).hexdigest()
    return actual == pinned[0]


def test_every_outbound_lap_passes_our_own_check(hs: ModuleType) -> None:
    # Floor: a moved directory or a broken glob must not pass by finding nothing.
    assert len(_laps(_OUTBOUND)) >= 120, f"too few outbound laps under {_OUTBOUND}"
    refused = {
        name: problems
        for name, problems in _refused(hs, _OUTBOUND).items()
        if not _is_pinned(name)
    }
    assert not refused, (
        "outbound lap(s) of ours that our own `handshake.py --check` refuses: fix "
        "the lap before it is announced (a held lap may still be edited), never "
        "add it to _HISTORICAL_REFUSALS:\n  "
        + "\n  ".join(f"{name}: {problems[0]}" for name, problems in refused.items())
    )


def test_every_pinned_refusal_is_exact(hs: ModuleType) -> None:
    """Each pin still exists with its bytes and is still refused. A pin that
    outlives its subject silently widens to cover whatever takes the name next."""
    refused = _refused(hs, _OUTBOUND)
    for name, (sha, why) in _HISTORICAL_REFUSALS.items():
        path = _OUTBOUND / name
        assert path.is_file(), f"pinned refusal {name} no longer exists: drop it"
        assert hashlib.sha256(path.read_bytes()).hexdigest() == sha, (
            f"{name}'s bytes changed: a sent lap is never edited (§4a)"
        )
        assert name in refused, f"{name} now passes --check: remove its pin"
        assert why, name
    assert len(_HISTORICAL_REFUSALS) <= 15, "this set may only shrink"


def test_the_sweep_refuses_a_lap_with_its_sections_gone(
    hs: ModuleType, tmp_path: Path
) -> None:
    """Non-vacuity, against the real shape: the newest lap passes as filed, and
    the same lap with every heading turned to prose is refused."""
    newest = max(
        _laps(_OUTBOUND),
        key=lambda path: hs.name_round_and_lap(path) or (0, 0),
    )
    assert not hs.check_outbound_paths(newest), f"{newest.name} no longer passes"
    text = newest.read_text(encoding="utf-8")
    flattened = re.sub(r"(?m)^#+[ \t]*", "", text)  # every heading now prose
    assert flattened != text, "the positive control has no headings to remove"
    (tmp_path / newest.name).write_text(flattened, encoding="utf-8")
    assert newest.name in _refused(hs, tmp_path)
