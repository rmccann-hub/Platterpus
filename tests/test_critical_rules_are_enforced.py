"""Executable gates for the `CLAUDE.md` rules that had none.

**Why this file exists.** An audit (2026-08-28) walked every Critical rule and
Code convention in `CLAUDE.md` and asked one question of each: *what would fail
if somebody broke this tomorrow?* For a number of them — including headline
Critical rules — the answer was "nothing". They were prose, and prose binds
whoever last read it. `CLAUDE.md` says this about itself, twice: *"a comment
where a check belongs is not a fix"*, and *"a rule about a gate stated in a file
the gate does not read is a rule with no subject."*

So this module is the missing subject for six of them:

===  =============================================================  ============
#    Rule                                                           Sweep
===  =============================================================  ============
1    Critical #10 — `from __future__ import annotations` everywhere  §1
2    Critical #10 — `Signal(object)` payload named in the class body §2
3    Critical #5  — no bypass of the MusicBrainz query path          §3
4    Critical #1  — flagged deps go through an adapter               §4
5    Convention   — snake_case / PascalCase / SCREAMING_SNAKE_CASE   §5
6    Convention   — ~300-line module heuristic (a RATCHET, not a cap) §6
===  =============================================================  ============

**How every sweep here is built**, because this repo has paid for each of these:

* **The population comes off disk, never from a list.** A hand-maintained
  inventory of "the places this could go wrong" decays invisibly
  (`docs/testing.md` §5.af). Every sweep below walks `src/platterpus` with
  `rglob` and parses with `ast`; §6's size ratchet walks `scripts/` and `build/`
  as well, with a floor of its own (2026-10-05, TASKS `scripts-outside-gates`).
* **Every sweep asserts a floor on that population.** *"Can this check be
  satisfied by finding nothing?"* is the most-cited question in `CLAUDE.md`, and
  a sweep whose glob silently returns nothing passes having examined nothing.
  Each sweep asserts it saw a plausible minimum before it believes its own
  verdict.
* **Every sweep has a non-triviality twin** that proves the detector can FIRE
  against constructed text, and — where the detector could over-fire — that it
  stays quiet on the legitimate shape. Only the pair is a check. A detector
  proven only by "it passes on the real tree" is indistinguishable from one that
  returns the empty set.
* **`ast`, never `grep`.** Three of these rules are about text that *looks like*
  code: `logging.getLogger("musicbrainzngs")` is not an import, and the three
  prose paragraphs in `main_window*.py` that discuss ``Signal(object)`` are not
  declarations. A regex sweep reports all four and is then disbelieved.

**The allowlists below are DEBT LEDGERS, not exemptions.** Three of these
sweeps fail against the tree as it stands. Those failures are findings, and the
entries record them so the ratchet can bite on the *next* one — every entry says
what is actually wrong and what the fix is. They may shrink; a test below
enforces that they may not grow. Read them as a to-do list, not as a set of
blessed cases: `CLAUDE.md`'s own warning is that *"a loosened assertion with a
confident comment is worse than no assertion"*, so none of these comments claims
the subject is fine.

**Deliberately NOT parametrized.** `tests/test_dynamic_sweeps_declare_a_floor.py`
polices `@pytest.mark.parametrize` over a computed population, because an empty
population generates zero cases and pytest reports success. Every sweep here is a
plain test that loops internally and asserts a floor, which sidesteps that
failure mode entirely rather than registering an exemption from it.
"""

from __future__ import annotations

import ast
import re
import subprocess
from pathlib import Path
from typing import Final, NamedTuple

import pytest
from conftest import maintained_tooling_modules, repo_files

REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
SRC_ROOT: Final[Path] = REPO_ROOT / "src" / "platterpus"
CLAUDE_MD: Final[Path] = REPO_ROOT / "CLAUDE.md"

#: Floor on the module population every sweep here walks. 156 modules today; a
#: bar well under that catches a broken glob (a moved package, a renamed source
#: root) without tripping on ordinary consolidation. Without it, a `rglob` that
#: matched nothing would make every assertion below vacuously true — which is the
#: single defect `CLAUDE.md` names most often.
_MIN_SOURCE_MODULES: Final[int] = 120


# ─────────────────────────────────────────────────────────────────────────────
# Shared helpers. Everything below derives its subject through these, so there
# is one definition of "the source tree" and it cannot drift between sweeps.
# ─────────────────────────────────────────────────────────────────────────────


def _source_modules() -> list[Path]:
    """Every Python module under `src/platterpus`, sorted for stable messages."""
    return sorted(SRC_ROOT.rglob("*.py"))


def _rel(path: Path) -> str:
    """A module's path relative to the package root — what the messages print."""
    return path.relative_to(SRC_ROOT).as_posix()


def _parsed(path: Path) -> tuple[ast.Module, list[str]]:
    """A module's AST plus its raw lines.

    The lines come back alongside the tree because two of the rules here are
    about **comments**, which the AST discards. Re-reading the file per sweep
    would be the alternative; handing both back from one read keeps the two views
    of a module guaranteed to be of the same bytes.
    """
    text = path.read_text(encoding="utf-8")
    return ast.parse(text), text.splitlines()


# ─────────────────────────────────────────────────────────────────────────────
# §1 — Critical rule #10: `from __future__ import annotations` in every module.
#
# Why it matters beyond style: without it, every annotation is evaluated at
# import time, so a forward reference or a heavy typing-only import becomes a
# runtime cost and a runtime failure rather than a checker's problem. The rule is
# stated absolutely in `CLAUDE.md` — "in every module" — so this sweep is
# absolute too, and the modules that do not comply are ledgered rather than
# quietly excused.
# ─────────────────────────────────────────────────────────────────────────────


#: DEBT LEDGER — modules that lack the import today. NOT a list of blessed
#: exemptions: the rule says "every module", and each entry below is a real
#: violation of it. The ledger exists so the sweep can bite on the *next* module
#: to drop the import while the existing nine are fixed separately. It may only
#: shrink (enforced below).
_MODULES_MISSING_FUTURE_ANNOTATIONS: Final[dict[str, str]] = {
    # EMPTY, and it stays empty. When this sweep was first written it held
    # nine entries — six package `__init__.py` files, the two entry points and
    # the generated offsets table. All nine were fixed the same day rather than
    # recorded, because a ledger of fifteen exemptions is fifteen places this
    # file is blind, and the fixes were one line each. The generated one was
    # fixed in `scripts/update_drive_offsets.py`'s TEMPLATE, not in its output:
    # editing the output would be undone by the next regeneration with no
    # failure in between.
}


def _declares_future_annotations(tree: ast.Module) -> bool:
    """True if this module has `from __future__ import annotations`.

    AST rather than a substring search, so the sentence *"every module needs
    `from __future__ import annotations`"* sitting in a docstring — which is
    exactly the text this file's own docstring contains — is not mistaken for the
    import itself.
    """
    return any(
        isinstance(node, ast.ImportFrom)
        and node.module == "__future__"
        and any(alias.name == "annotations" for alias in node.names)
        for node in tree.body
    )


def _modules_without_future_annotations() -> list[str]:
    """Every module lacking the import, as package-relative paths."""
    return [
        _rel(path)
        for path in _source_modules()
        if not _declares_future_annotations(_parsed(path)[0])
    ]


def test_every_module_declares_future_annotations() -> None:
    """Critical rule #10, first clause. New modules must comply immediately."""
    modules = _source_modules()
    assert len(modules) >= _MIN_SOURCE_MODULES, (
        f"only {len(modules)} modules found under {SRC_ROOT} (floor "
        f"{_MIN_SOURCE_MODULES}) — the glob is broken, so this sweep's verdict "
        "means nothing. Fix the population before reading the result."
    )
    offenders = sorted(
        set(_modules_without_future_annotations())
        - set(_MODULES_MISSING_FUTURE_ANNOTATIONS)
    )
    assert not offenders, (
        "CLAUDE.md Critical rule #10 requires `from __future__ import "
        "annotations` in EVERY module; these do not have it:\n  "
        + "\n  ".join(offenders)
        + "\nAdd the import as the first statement after the module docstring. "
        "Do NOT add the module to _MODULES_MISSING_FUTURE_ANNOTATIONS — that "
        "ledger only shrinks."
    )


def test_the_future_annotations_ledger_only_shrinks() -> None:
    """The part with teeth: a ledger that can be widened is a comment.

    Both directions. An entry that has been fixed must leave the list, or the
    ledger starts describing a tree that has moved on — the invisible decay
    `CLAUDE.md` describes under *"does this document promise completeness?"*
    """
    missing = set(_modules_without_future_annotations())
    assert len(_MODULES_MISSING_FUTURE_ANNOTATIONS) <= 9, (
        f"the ledger has grown to {len(_MODULES_MISSING_FUTURE_ANNOTATIONS)}. It "
        "was 9 when written (2026-08-28) and may only get smaller — add the "
        "import to the module instead of widening the exemption."
    )
    fixed = sorted(set(_MODULES_MISSING_FUTURE_ANNOTATIONS) - missing)
    assert not fixed, (
        f"{fixed} now declare the import — delete their ledger entries and lower "
        "the bound above, so the ratchet keeps ratcheting."
    )


def test_the_future_annotations_detector_fires_and_does_not_over_fire() -> None:
    """Non-triviality twin. Proves the detector can say NO as well as yes.

    Case 3 is the one that matters: a module whose *prose* names the import must
    still be reported as missing it. That is the "mentioning is not doing" trap
    this repo has hit twice with vacuous detectors, and it is why this sweep
    parses instead of grepping.
    """
    compliant = ast.parse('"""Doc."""\nfrom __future__ import annotations\nX = 1\n')
    assert _declares_future_annotations(compliant)

    bare = ast.parse('"""Doc."""\nX: int = 1\n')
    assert not _declares_future_annotations(bare), (
        "the detector passed a module with no `__future__` import at all — it "
        "cannot fail, so every green run above is meaningless"
    )

    only_mentioned = ast.parse(
        '"""Every module needs `from __future__ import annotations`."""\nX = 1\n'
    )
    assert not _declares_future_annotations(only_mentioned), (
        "a docstring that NAMES the import satisfied the detector. A substring "
        "search does this; the check must read the import statement."
    )

    other_future = ast.parse("from __future__ import division\n")
    assert not _declares_future_annotations(other_future), (
        "a different `__future__` import satisfied the detector — it is matching "
        "the module, not the feature"
    )


# ─────────────────────────────────────────────────────────────────────────────
# §2 — Critical rule #10: `Signal(object)` payload types named in the class body.
#
# The rule, verbatim: "PySide6 `Signal` payload types named in the class body —
# `Signal(object)  # list[DriveDescriptor]` — because Qt's queued connections
# force `object` and the comment is the only remaining type information."
#
# So the subject is any Signal carrying a bare `object`, and the requirement is
# that a type is NAMED next to it. Two design decisions, both deliberate:
#
#   * A payload named in the contiguous comment block IMMEDIATELY ABOVE the
#     declaration counts, not only a trailing comment. The rule's words are "in
#     the class body"; the trailing form is its example, not its scope. Ten of
#     the eleven leading-comment sites in `main_window.py` name their payload in
#     more detail than a trailing comment could hold ("with a
#     main_window_rip.TaggingResult — how the unknown-album tagging pass went"),
#     and failing them would be a check failing for the wrong reason.
#   * "Names a type" is not "has a comment". A comment-presence check is
#     satisfied by any prose — `CLAUDE.md`'s *"can it be satisfied by the wrong
#     thing?"* — so the comment must contain a token that looks like a type: a
#     CamelCase identifier with an internal case change (`TaggingResult`,
#     `main_window_rip.TaggingResult`), or a subscripted builtin generic
#     (`list[...]`, `dict[...]`). All-caps acronyms are excluded on purpose:
#     these comments are dense with "GUI", "Qt", "CTDB" and "FLAC", and counting
#     those as type names is precisely how this check would rot into decoration.
#
# What this cannot prove: that the named type is the RIGHT one. No static check
# can — Qt has erased it by then. It answers "did somebody write the type down",
# which is the whole of what the rule asks for.
# ─────────────────────────────────────────────────────────────────────────────


#: A CamelCase identifier with an internal lower→upper transition, optionally
#: dotted (`evidence_bundle.BundleResult`), or a subscripted builtin container.
#: Anchored on a word boundary so `sha256` and `GUI` do not match.
_TYPE_NAME: Final[re.Pattern[str]] = re.compile(
    r"\b(?:[A-Za-z_][A-Za-z0-9_]*\.)?[A-Z][a-z0-9_]+[A-Z][A-Za-z0-9_]*"
    r"|\b(?:list|dict|tuple|set|frozenset|Sequence|Mapping|Iterable)\["
)

#: DEBT LEDGER — object-payload signals whose neighbouring comment describes the
#: payload without naming a type. NOT blessed: each is a real gap in rule #10.
#: Shrink-only (enforced below).
_SIGNALS_WITHOUT_A_NAMED_PAYLOAD: Final[dict[str, str]] = {
    # EMPTY. Held one entry when written — `checksums_done`, whose comment
    # described the value ("the {relpath: sha256} digest map") without naming a
    # type. Fixed rather than recorded: the payload is `dict[str, str]`.
}


def _object_payload_signals() -> list[tuple[str, str, str]]:
    """Every `x = Signal(..., object, ...)` in src, with the comment beside it.

    Returns `(key, signal_name, comment_text)` where `key` is
    ``<module>:<signal>`` and `comment_text` is the trailing comment plus the
    contiguous comment block immediately above the declaration.
    """
    found: list[tuple[str, str, str]] = []
    for path in _source_modules():
        tree, lines = _parsed(path)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign):
                continue
            call = node.value
            if not isinstance(call, ast.Call):
                continue
            callee = call.func
            callee_name = (
                callee.id
                if isinstance(callee, ast.Name)
                else getattr(callee, "attr", "")
            )
            if callee_name != "Signal":
                continue
            # Only a BARE `object` argument loses its type. `Signal(str)` and
            # `Signal(bool, str)` are self-describing and out of scope.
            if not any(
                isinstance(arg, ast.Name) and arg.id == "object" for arg in call.args
            ):
                continue
            target = node.targets[0]
            if not isinstance(target, ast.Name):
                continue
            found.append(
                (
                    f"{_rel(path)}:{target.id}",
                    target.id,
                    _comment_context(lines, node.lineno),
                )
            )
    return found


def _comment_context(lines: list[str], lineno: int) -> str:
    """The trailing comment on `lineno` plus the comment block directly above it.

    Both halves, joined, because the codebase uses both forms and the rule asks
    only that the type be named *in the class body*. The block above stops at the
    first non-comment line, so a comment attached to a different declaration
    three lines up is never borrowed.
    """
    parts: list[str] = []
    index = lineno - 2
    while index >= 0 and lines[index].strip().startswith("#"):
        parts.append(lines[index].strip().lstrip("#").strip())
        index -= 1
    parts.reverse()
    declaration = lines[lineno - 1]
    hash_at = declaration.find("#")
    if hash_at != -1:
        parts.append(declaration[hash_at + 1 :].strip())
    return " ".join(parts)


def test_every_object_payload_signal_names_its_payload_type() -> None:
    """Critical rule #10, the `Signal(object)` clause."""
    signals = _object_payload_signals()
    # 29 object-payload signals today across 11 modules. The floor guards the
    # AST shape: PySide6 could be imported as `QtCore.Signal`, a refactor could
    # move the declarations, and either would silently empty this sweep.
    assert len(signals) >= 20, (
        f"only {len(signals)} object-payload Signals found (floor 20) — the AST "
        "matcher has stopped recognising the declaration shape, so a green run "
        "here proves nothing. Check `_object_payload_signals` before trusting it."
    )
    offenders = sorted(
        key
        for key, _name, comment in signals
        if not _TYPE_NAME.search(comment)
        and key not in _SIGNALS_WITHOUT_A_NAMED_PAYLOAD
    )
    assert not offenders, (
        "CLAUDE.md Critical rule #10: a `Signal(object)` must name its payload "
        "type in the class body, because Qt's queued connections erase it and "
        "the comment is the only type information left. These name none:\n  "
        + "\n  ".join(offenders)
        + "\nAdd a trailing comment naming the type — `Signal(object)  # "
        "list[DriveDescriptor]` — or name it in the comment block directly "
        "above. Do NOT add an entry to _SIGNALS_WITHOUT_A_NAMED_PAYLOAD."
    )


def test_the_signal_payload_ledger_only_shrinks() -> None:
    """Two-way ratchet: it may not grow, and it may not go stale."""
    signals = _object_payload_signals()
    assert len(_SIGNALS_WITHOUT_A_NAMED_PAYLOAD) <= 1, (
        f"the ledger has grown to {len(_SIGNALS_WITHOUT_A_NAMED_PAYLOAD)}. It was "
        "1 when written (2026-08-28) and may only shrink."
    )
    unnamed = {key for key, _name, comment in signals if not _TYPE_NAME.search(comment)}
    resolved = sorted(set(_SIGNALS_WITHOUT_A_NAMED_PAYLOAD) - unnamed)
    assert not resolved, (
        f"{resolved} now name a payload type (or no longer exist) — delete the "
        "ledger entry and lower the bound above."
    )


def test_the_payload_detector_fires_and_does_not_over_fire() -> None:
    """Non-triviality twin, both directions.

    The over-fire half is the important one here. Widening "names a type" to
    "has a comment" would let `checksums_done`'s prose pass, and widening the
    pattern to any capitalised word would let "GUI thread" pass — this asserts
    neither happens, so the ledger entry above stays a real finding rather than
    an artefact of a sloppy regex.
    """
    # FIRES: a bare declaration with no comment at all.
    assert not _TYPE_NAME.search(_comment_context(["finished = Signal(object)"], 1))
    # FIRES: prose that describes the payload without naming a type — the
    # `checksums_done` shape, reproduced so the ledger entry is falsifiable.
    prose = [
        "# Emitted from a daemon thread; queued to the GUI thread with the",
        "# {relpath: sha256} digest map once every audio file has been hashed.",
        "checksums_done = Signal(object)",
    ]
    assert not _TYPE_NAME.search(_comment_context(prose, 3)), (
        "prose naming no type satisfied the detector — 'GUI' or 'sha256' is "
        "being read as a type name, which makes this whole sweep decoration"
    )
    # DOES NOT over-fire: the rule's own example, trailing form.
    trailing = ["finished = Signal(object)  # list[DriveDescriptor]"]
    assert _TYPE_NAME.search(_comment_context(trailing, 1))
    # DOES NOT over-fire: the leading-block form the codebase actually uses,
    # including the dotted `module.TypeName` spelling.
    leading = [
        "# Emitted from the post-rip thread; queued to the GUI thread with a",
        "# main_window_rip.TaggingResult saying how the tagging pass went.",
        "tagging_done = Signal(object)",
    ]
    assert _TYPE_NAME.search(_comment_context(leading, 3))
    # DOES NOT borrow a comment belonging to a different declaration: a blank
    # line between the block and the signal breaks the association.
    detached = [
        "# BundleResult, for the signal below this blank line.",
        "",
        "finished = Signal(object)",
    ]
    assert not _TYPE_NAME.search(_comment_context(detached, 3)), (
        "the comment context walked past a non-comment line and borrowed a "
        "comment attached to something else"
    )


# ─────────────────────────────────────────────────────────────────────────────
# §3 — Critical rule #5: no bypass of the MusicBrainz query path.
#
# "Always query MusicBrainz via the `MusicBrainzClient` adapter (currently backed
# by `python-musicbrainzngs`)." The enforceable half of that is the import: if
# only the adapter can import the library, only the adapter can query it.
#
# The allowed importer is DERIVED, not guessed — it is whichever module under
# `adapters/` does the importing. The check is then "no importer outside
# `adapters/`", plus a floor asserting an importer exists at all (an import
# restriction on a library nobody imports is a check that cannot fail).
# ─────────────────────────────────────────────────────────────────────────────


def _modules_importing(top_level: str) -> list[str]:
    """Every module that imports `top_level`, as package-relative paths.

    AST, so that `logging.getLogger("musicbrainzngs")` in `logging_setup.py` —
    which configures the library's log level and touches nothing else — is not
    counted. A grep reports it, and a reviewer who checks one false positive
    stops checking the rest.
    """
    importers: list[str] = []
    for path in _source_modules():
        tree, _lines = _parsed(path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import) and any(
                alias.name.split(".")[0] == top_level for alias in node.names
            ):
                importers.append(_rel(path))
                break
            if (
                isinstance(node, ast.ImportFrom)
                and node.level == 0
                and (node.module or "").split(".")[0] == top_level
            ):
                importers.append(_rel(path))
                break
    return importers


def test_musicbrainzngs_is_imported_only_by_its_adapter() -> None:
    """Critical rule #5 / #1: one seam to MusicBrainz, and it is the adapter."""
    modules = _source_modules()
    assert len(modules) >= _MIN_SOURCE_MODULES, (
        f"only {len(modules)} modules examined (floor {_MIN_SOURCE_MODULES}) — "
        "the population is broken, so 'nobody bypasses the adapter' is not a "
        "finding"
    )
    importers = _modules_importing("musicbrainzngs")
    assert importers, (
        "NOTHING in src imports `musicbrainzngs`. Either the adapter has been "
        "re-backed (in which case retarget this sweep at whatever library now "
        "backs MusicBrainzClient) or the import detector is broken — but as "
        "written this check can no longer fail, and Critical rule #5 is "
        "unguarded again."
    )
    outside = sorted(name for name in importers if not name.startswith("adapters/"))
    assert not outside, (
        "CLAUDE.md Critical rule #5 — always query MusicBrainz through the "
        "MusicBrainzClient adapter — and Critical rule #1, which makes the "
        "adapter mandatory for this unmaintained library. These import it "
        f"directly:\n  {chr(10).join(outside)}\n"
        f"Route the call through `{importers[0]}` instead."
    )
    assert len(importers) == 1, (
        f"{len(importers)} adapter modules import musicbrainzngs: {importers}. "
        "Critical rule #1 asks for ONE thin adapter so a replacement is a "
        "single-file job; two seams to the same library are two things to "
        "rewrite and two places that can disagree about its error shapes."
    )


def test_the_import_detector_fires_and_ignores_a_mere_mention() -> None:
    """Non-triviality twin for the import sweep.

    The second half is the one with history: `logging_setup.py` names
    `musicbrainzngs` as a *logger name* string and would be a false positive for
    any text search, so this pins that the detector reads imports.
    """
    assert _modules_importing("musicbrainzngs"), "the detector finds no importer"
    assert not _modules_importing("no_such_library_anywhere"), (
        "the detector claims a library that does not exist is imported — it is "
        "matching something other than an import"
    )
    # The mention-is-not-an-import case, asserted against the real module rather
    # than a constructed one, so it stays true of the file that actually does it.
    assert "logging_setup.py" not in _modules_importing("musicbrainzngs"), (
        "logging_setup.py was counted as an importer. It only passes the string "
        '"musicbrainzngs" to logging.getLogger — if that now reads as an import, '
        "this sweep is a text search wearing an AST costume"
    )


# ─────────────────────────────────────────────────────────────────────────────
# §4 — Critical rule #1: external / unmaintained deps go through an adapter.
#
# The rule names its own subjects: "Currently flagged: `python-musicbrainzngs`
# and `appimage-builder` (if ever reached for) are unmaintained; `cyanrip` is the
# external ripper (actively maintained, but still an external CLI)."
#
# So this sweep READS THE RULE rather than restating it. If the flagged list
# changes in `CLAUDE.md`, the new name arrives here unclassified and this fails
# until somebody says which kind it is — which is the only way a gate over a
# prose rule can stay in step with the prose.
#
# Each flagged name is one of two kinds, and the kind decides the check:
#
#   * `python-import` — reachable by `import`. The adapter rule is enforceable
#     statically: every importer must live under `adapters/`.
#   * `external-cli` — reachable only by spawning a process. An import check
#     CANNOT enforce the adapter rule for these, and pretending otherwise would
#     be a check that passes for the wrong reason. What is enforced here is the
#     weaker, still-real claim that it has not quietly BECOME an import (that
#     would be a new seam with no adapter); the subprocess route is gated
#     elsewhere and each entry names where.
# ─────────────────────────────────────────────────────────────────────────────


#: How each flagged dependency is reachable from our code, and — for the ones an
#: import check cannot cover — which gate does cover them. A two-way ratchet: a
#: name added to Critical rule #1 fails until it is classified here, and an entry
#: for a name the rule no longer flags fails too, so this cannot describe a rule
#: that has moved on.
_FLAGGED_DEPENDENCY_KIND: Final[dict[str, str]] = {
    # Imported by `adapters/musicbrainz_client.py`. §3 above is the detailed
    # gate; it is repeated here through the generic mechanism so that the
    # coverage claim is derived from the rule rather than asserted by me.
    "python-musicbrainzngs": "python-import",
    # Rule #2: "Do not use `appimage-builder` without stopping and asking
    # first." It is a build tool, invoked as a command, never imported — the
    # check below is that it has not become an import. That is deliberately
    # narrow: nothing static can prove `build/build_appimage.sh` did not shell
    # out to it, and a check claiming otherwise would be worse than none.
    "appimage-builder": "external-cli",
    # The ripper. Reached by spawning `~/.local/bin/cyanrip` through
    # `adapters/cyanrip_backend.py`; there is no Python package to import. Its
    # real route is swept by `tests/test_ripper_spawn_sites_are_enumerated.py`,
    # which enumerates every module that can start a child process and requires
    # the rip routes to delegate to the `-N` chokepoint. Not duplicated here —
    # two implementations of one check are two things that can disagree.
    "cyanrip": "external-cli",
}

_VALID_KINDS: Final[frozenset[str]] = frozenset({"python-import", "external-cli"})


def _flagged_dependencies() -> list[str]:
    """The dependency names Critical rule #1 flags, read out of `CLAUDE.md`.

    Scoped to the "Currently flagged: … Every call into these" sentence so the
    backticked `RipBackend` and `adapters/rip_backend.py` later in the same rule
    are not mistaken for dependencies.
    """
    text = CLAUDE_MD.read_text(encoding="utf-8")
    match = re.search(r"Currently flagged:(.*?)Every call into these", text, re.S)
    if match is None:
        return []
    return re.findall(r"`([^`]+)`", match.group(1))


def _import_name(flagged: str) -> str:
    """The module name a flagged distribution would be imported under.

    `python-musicbrainzngs` → `musicbrainzngs`, `appimage-builder` →
    `appimage_builder`: the distro `python-` prefix is not part of the import
    path, and PyPI's hyphens become underscores. Derived rather than tabled, so
    a newly flagged name needs no mapping entry.
    """
    stem = flagged.removeprefix("python-")
    return stem.replace("-", "_")


def test_the_flagged_dependency_list_is_read_from_the_rule() -> None:
    """Floor on §4's population — it comes from prose, which can be reworded."""
    flagged = _flagged_dependencies()
    assert len(flagged) >= 3, (
        f"Critical rule #1's 'Currently flagged:' sentence yielded {flagged!r} "
        "(expected at least 3 names). Either the rule was reworded or the "
        "extraction broke — until this is fixed, every §4 assertion below is "
        "about an empty list and cannot fail."
    )


def test_every_flagged_dependency_is_classified() -> None:
    """Two-way ratchet between `CLAUDE.md`'s rule #1 and this file.

    The point is that a NEW flagged dependency cannot be added to the rule and
    then quietly go ungated: it lands here unclassified and fails.
    """
    flagged = set(_flagged_dependencies())
    unclassified = sorted(flagged - set(_FLAGGED_DEPENDENCY_KIND))
    assert not unclassified, (
        f"Critical rule #1 flags {unclassified}, which this sweep does not know "
        "how to check. Classify each in _FLAGGED_DEPENDENCY_KIND as "
        "'python-import' (an import check applies) or 'external-cli' (say which "
        "gate covers its real route)."
    )
    stale = sorted(set(_FLAGGED_DEPENDENCY_KIND) - flagged)
    assert not stale, (
        f"{stale} are classified here but no longer flagged by Critical rule #1. "
        "Remove the entries — a classification of a rule that has moved on is a "
        "map that is wrong by omission."
    )
    bad_kinds = sorted(
        f"{name}={kind}"
        for name, kind in _FLAGGED_DEPENDENCY_KIND.items()
        if kind not in _VALID_KINDS
    )
    assert not bad_kinds, f"unknown kind(s): {bad_kinds}; valid: {sorted(_VALID_KINDS)}"


def test_no_flagged_dependency_is_imported_outside_an_adapter() -> None:
    """Critical rule #1: "Adapter modules are mandatory, not optional."

    For a `python-import` dependency this is the whole rule, statically. For an
    `external-cli` one it is the narrower claim that it has not become an import
    behind the adapter layer's back — stated plainly so nobody reads this test's
    green as proof the subprocess route is guarded. It is not; the entry in
    `_FLAGGED_DEPENDENCY_KIND` names the gate that is.
    """
    modules = _source_modules()
    assert len(modules) >= _MIN_SOURCE_MODULES, (
        f"only {len(modules)} modules examined (floor {_MIN_SOURCE_MODULES}) — "
        "the sweep looked at nothing, so it found nothing"
    )
    problems: list[str] = []
    for flagged, kind in sorted(_FLAGGED_DEPENDENCY_KIND.items()):
        importers = _modules_importing(_import_name(flagged))
        outside = [name for name in importers if not name.startswith("adapters/")]
        if kind == "python-import":
            if not importers:
                problems.append(
                    f"{flagged}: classified 'python-import' but NOTHING imports "
                    f"`{_import_name(flagged)}`. Either it is really an "
                    "external-cli, or the check is now unfalsifiable."
                )
            problems += [
                f"{flagged}: imported by {name}, which is not an adapter"
                for name in outside
            ]
        else:
            problems += [
                f"{flagged}: classified 'external-cli' but {name} now IMPORTS "
                f"`{_import_name(flagged)}`. That is a new seam with no adapter "
                "— add one under `adapters/` and reclassify."
                for name in importers
            ]
    assert not problems, (
        "CLAUDE.md Critical rule #1 — every call into a flagged external or "
        "unmaintained dependency goes through a thin adapter module:\n  "
        + "\n  ".join(problems)
    )


def test_the_flagged_dependency_checks_can_fail() -> None:
    """Non-triviality twin for §4.

    Two ways this sweep could be decoration: the rule-extraction could return an
    empty list, or `_import_name` could produce a module name nothing could ever
    match. Both are asserted against directly.
    """
    assert _import_name("python-musicbrainzngs") == "musicbrainzngs"
    assert _import_name("appimage-builder") == "appimage_builder"
    assert _import_name("cyanrip") == "cyanrip"
    # The `python-import` branch is reachable and does real work today: exactly
    # one flagged name resolves to a library that is genuinely imported.
    live = [
        name
        for name, kind in _FLAGGED_DEPENDENCY_KIND.items()
        if kind == "python-import" and _modules_importing(_import_name(name))
    ]
    assert live, (
        "no flagged dependency is actually imported anywhere, so the "
        "adapter-boundary assertion is empty-vs-empty and cannot fail"
    )


# ─────────────────────────────────────────────────────────────────────────────
# §5 — Code convention: "snake_case for functions, variables, modules;
# PascalCase for classes; SCREAMING_SNAKE_CASE for module-level constants."
#
# SCOPE, stated rather than implied — `CLAUDE.md`: *"Scoping a sweep is fine.
# Scoping it silently while the rule claims everything is the defect."*
#
#   IN  — module filenames, class names, function/method names, and module-level
#         CONSTANTS.
#   OUT — local variables, parameters, comprehension targets, and module-level
#         type aliases. Type aliases are PascalCase by Python convention
#         (`Runner = Callable[...]`), so a "module-level names must be
#         SCREAMING_SNAKE" sweep reports ~12 correct declarations as violations;
#         a list of excuses that long enforces nothing. Locals are left out
#         because ruff's `N` ruleset is the right tool and is not enabled here
#         (`[tool.ruff] select = E,F,W,I,B,UP`) — which is also why the
#         `noqa: N802` markers in this codebase are documentation rather than
#         enforcement, and why five real Qt overrides never acquired one.
#
# The exemption signal is the codebase's own: a `noqa: N802` comment on the `def`
# line, used for Qt/stdlib API overrides where the name is not ours to choose. It is
# read from the source, not reinvented as a list of method names here.
# ─────────────────────────────────────────────────────────────────────────────


_SNAKE: Final[re.Pattern[str]] = re.compile(r"_{0,2}[a-z][a-z0-9_]*_{0,2}")
_PASCAL: Final[re.Pattern[str]] = re.compile(r"_?[A-Z][A-Za-z0-9]*")
_SCREAMING: Final[re.Pattern[str]] = re.compile(r"_{0,2}[A-Z][A-Z0-9_]*")

#: Method names that override a framework base class whose API is not ours, and
#: which are missing the repo's own `noqa: N802` marker.
#:
#: DEBT LEDGER, not an exemption list. Every entry IS a legitimate override —
#: the fix is one comment on the `def` line, after which the generic exemption
#: covers it and the entry is deleted. They are listed here rather than pattern-
#: matched (`*Event`, `rowCount`, …) on purpose: a pattern would also exempt a
#: method of ours that happened to be spelled that way, and the marker is the
#: signal the codebase already chose. Shrink-only (enforced below).
_NON_SNAKE_FUNCTIONS_MISSING_THE_MARKER: Final[dict[str, str]] = {
    # EMPTY. Held five entries when written — `doRollover` and four
    # `QAbstractTableModel` overrides, all legitimate, none marked. They are
    # marked now, and the deeper finding was fixed with them: ruff's naming
    # rules were NOT enabled, so all sixteen N802 suppression markers in `src`
    # suppressed a rule that never ran. `pyproject.toml` now selects
    # N801/N802/N804/N805 for `src` (0 findings) and exempts `tests` (113), so
    # this sweep is the belt and the linter is the braces.
}

#: Methods that mutate a container in place. A module-level name on the receiving
#: end of one of these is module STATE, not a constant, so snake_case is correct
#: for it and the SCREAMING_SNAKE rule does not apply.
_MUTATING_METHODS: Final[frozenset[str]] = frozenset(
    {
        "append",
        "extend",
        "insert",
        "remove",
        "pop",
        "clear",
        "sort",
        "reverse",
        "add",
        "discard",
        "update",
        "setdefault",
        "popitem",
    }
)


def _is_literal(value: ast.expr) -> bool:
    """True if `value` is a literal constant — the shape a constant has.

    Deliberately narrow. `log = logging.getLogger(__name__)` is a Call and
    `Runner = Callable[[str], int]` is a Subscript; neither is a constant, and
    including them is how this check would start reporting correct code.
    """
    if isinstance(value, ast.Constant):
        return True
    if isinstance(value, ast.Tuple | ast.List | ast.Set):
        return all(_is_literal(element) for element in value.elts)
    if isinstance(value, ast.Dict):
        return all(key is not None and _is_literal(key) for key in value.keys) and all(
            _is_literal(item) for item in value.values
        )
    if isinstance(value, ast.UnaryOp) and isinstance(value.op, ast.USub):
        return _is_literal(value.operand)
    return False


def _rebound_or_mutated(tree: ast.Module) -> set[str]:
    """Module-level names that are written to after their first binding.

    A name that is `global`-declared, augmented, index-assigned or mutated
    in place is module *state*, whatever it was initialised to — `False` and `[]`
    are literals, and `_fatal_dialog_open`/`_abandoned_threads` are variables.
    Without this the convention sweep reports three correct snake_case variables
    as mis-named constants, which is the "satisfied by the wrong thing" failure.
    """
    written: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Global):
            written.update(node.names)
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            written.add(node.target.id)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Subscript | ast.Attribute) and isinstance(
                    target.value, ast.Name
                ):
                    written.add(target.value.id)
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in _MUTATING_METHODS
            and isinstance(node.func.value, ast.Name)
        ):
            written.add(node.func.value.id)
    return written


def _module_level_constants(tree: ast.Module) -> list[tuple[str, int]]:
    """`(name, lineno)` for every module-level literal constant in `tree`."""
    state = _rebound_or_mutated(tree)
    bindings: dict[str, int] = {}
    constants: list[tuple[str, int]] = []
    for statement in tree.body:
        pairs: list[tuple[ast.Name, ast.expr]] = []
        if isinstance(statement, ast.Assign):
            pairs = [
                (target, statement.value)
                for target in statement.targets
                if isinstance(target, ast.Name)
            ]
        elif (
            isinstance(statement, ast.AnnAssign)
            and isinstance(statement.target, ast.Name)
            and statement.value is not None
        ):
            pairs = [(statement.target, statement.value)]
        for target, value in pairs:
            bindings[target.id] = bindings.get(target.id, 0) + 1
            if target.id.startswith("__") and target.id.endswith("__"):
                continue  # dunders are the language's names, not ours
            if target.id in state or bindings[target.id] > 1:
                continue  # written more than once → a variable
            if _is_literal(value):
                constants.append((target.id, target.lineno))
    return constants


def test_module_and_class_names_follow_the_convention() -> None:
    """snake_case modules, PascalCase classes."""
    modules = _source_modules()
    assert len(modules) >= _MIN_SOURCE_MODULES, (
        f"only {len(modules)} modules examined (floor {_MIN_SOURCE_MODULES})"
    )
    bad_modules: list[str] = []
    bad_classes: list[str] = []
    classes_seen = 0
    for path in modules:
        if not _SNAKE.fullmatch(path.stem):
            bad_modules.append(_rel(path))
        tree, _lines = _parsed(path)
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                classes_seen += 1
                if not _PASCAL.fullmatch(node.name):
                    bad_classes.append(f"{_rel(path)}:{node.lineno} {node.name}")
    assert classes_seen >= 100, (
        f"only {classes_seen} classes found (floor 100) — the AST walk is not "
        "reaching class definitions, so 'all class names are PascalCase' is not "
        "a finding"
    )
    assert not bad_modules, (
        "CLAUDE.md naming convention: module filenames are snake_case. "
        f"Rename:\n  {chr(10).join(bad_modules)}"
    )
    assert not bad_classes, (
        "CLAUDE.md naming convention: class names are PascalCase. "
        f"Rename:\n  {chr(10).join(bad_classes)}"
    )


def test_function_names_are_snake_case_or_marked_as_framework_overrides() -> None:
    """snake_case functions, with `noqa: N802` as the codebase's own exemption.

    A name we did not choose — `closeEvent`, `rowCount` — is not a convention
    violation, but it has to SAY so, or the sweep cannot tell it apart from a
    camelCase method somebody wrote by hand.
    """
    functions_seen = 0
    offenders: list[str] = []
    for path in _source_modules():
        tree, lines = _parsed(path)
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            functions_seen += 1
            if _SNAKE.fullmatch(node.name):
                continue
            # The marker sits on the `def` line, which is `node.lineno` even when
            # the signature wraps over several lines.
            if "N802" in lines[node.lineno - 1]:
                continue
            key = f"{_rel(path)}:{node.name}"
            if key not in _NON_SNAKE_FUNCTIONS_MISSING_THE_MARKER:
                offenders.append(f"{key} (line {node.lineno})")
    assert functions_seen >= 800, (
        f"only {functions_seen} functions examined (floor 800) — the walk is not "
        "reaching function definitions and this sweep proves nothing"
    )
    assert not offenders, (
        "CLAUDE.md naming convention: functions and methods are snake_case. "
        f"These are not:\n  {chr(10).join(offenders)}\n"
        "If the name is a framework override we do not control, mark the `def` "
        "line with a `noqa: N802 — Qt override` comment, as the rest of the "
        "codebase does. Do "
        "NOT add an entry to _NON_SNAKE_FUNCTIONS_MISSING_THE_MARKER."
    )


def test_the_unmarked_override_ledger_only_shrinks() -> None:
    """Two-way ratchet on §5's ledger."""
    assert len(_NON_SNAKE_FUNCTIONS_MISSING_THE_MARKER) <= 5, (
        f"the ledger has grown to {len(_NON_SNAKE_FUNCTIONS_MISSING_THE_MARKER)}. "
        "It was 5 when written (2026-08-28); the fix is one `noqa: N802` comment "
        "comment per entry, so it may only shrink."
    )
    still_unmarked: set[str] = set()
    for path in _source_modules():
        tree, lines = _parsed(path)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
                and not _SNAKE.fullmatch(node.name)
                and "N802" not in lines[node.lineno - 1]
            ):
                still_unmarked.add(f"{_rel(path)}:{node.name}")
    resolved = sorted(set(_NON_SNAKE_FUNCTIONS_MISSING_THE_MARKER) - still_unmarked)
    assert not resolved, (
        f"{resolved} are now marked (or gone) — delete the ledger entries and "
        "lower the bound above."
    )


def test_module_level_constants_are_screaming_snake_case() -> None:
    """SCREAMING_SNAKE_CASE for constants; module state stays snake_case."""
    constants_seen = 0
    offenders: list[str] = []
    for path in _source_modules():
        tree, _lines = _parsed(path)
        for name, lineno in _module_level_constants(tree):
            constants_seen += 1
            if not _SCREAMING.fullmatch(name):
                offenders.append(f"{_rel(path)}:{lineno} {name}")
    assert constants_seen >= 200, (
        f"only {constants_seen} module-level constants found (floor 200) — the "
        "detector has stopped recognising them, so a clean result here is not a "
        "clean codebase"
    )
    assert not offenders, (
        "CLAUDE.md naming convention: module-level CONSTANTS are "
        f"SCREAMING_SNAKE_CASE. These are not:\n  {chr(10).join(offenders)}\n"
        "If the name is really mutable module state rather than a constant, it "
        "will be excluded automatically once it is written to — check whether "
        "you meant `Final`."
    )


def test_the_naming_detectors_fire_and_do_not_over_fire() -> None:
    """Non-triviality twin for §5, one assertion per detector, both directions."""
    assert _SNAKE.fullmatch("_do_rip") and _SNAKE.fullmatch("__init__")
    assert not _SNAKE.fullmatch("closeEvent"), (
        "the snake_case matcher accepts camelCase"
    )
    assert _PASCAL.fullmatch("MainWindow") and not _PASCAL.fullmatch("main_window")
    assert _SCREAMING.fullmatch("_MIN_TRACKS") and not _SCREAMING.fullmatch("MinTracks")

    # The constant detector must EXCLUDE the three real shapes of module state,
    # or it reports correct code — the failure that would get this sweep deleted.
    logger_only = ast.parse("import logging\nlog = logging.getLogger(__name__)\n")
    assert not _module_level_constants(logger_only), (
        "a module-level logger was classified as a constant"
    )
    type_alias = ast.parse(
        "from collections.abc import Callable\nRunner = Callable[[str], int]\n"
    )
    assert not _module_level_constants(type_alias), (
        "a type alias was classified as a constant; type aliases are PascalCase "
        "by convention and reporting them would fill this sweep with excuses"
    )
    global_flag = ast.parse(
        "_open = False\n\n\ndef show() -> None:\n    global _open\n    _open = True\n"
    )
    assert not _module_level_constants(global_flag), (
        "a `global`-rebound flag was classified as a constant"
    )
    mutated_list = ast.parse(
        "_threads = []\n\n\ndef keep(t: object) -> None:\n    _threads.append(t)\n"
    )
    assert not _module_level_constants(mutated_list), (
        "a list mutated in place was classified as a constant"
    )
    # …and it must still FIND a real one, mis-named.
    real = ast.parse("MAX_TRACKS: int = 99\nbad_name: int = 1\n")
    assert {name for name, _line in _module_level_constants(real)} == {
        "MAX_TRACKS",
        "bad_name",
    }, "the constant detector no longer finds plain literal constants"


# ─────────────────────────────────────────────────────────────────────────────
# §6 — Code convention: "Split when a file exceeds ~300 lines… The line count is
# a *heuristic for cohesion*, not a hard cap."
#
# A hard failure would therefore be WRONG: the rule explicitly refuses to be a
# cap, and 66 modules are over the line today, several of them legitimately
# (`accuraterip_offsets_data.py` is a generated blob; `parsers/cyanrip_log.py` is
# one cohesive parser). Failing them all would produce a test everyone disables,
# which is worse than no test.
#
# So it is a RATCHET, the shape this repo already uses for
# `test_qthread_ownership.py::_WORKERS_WITHOUT_CANCEL`: the current set is
# recorded with its counts, and the sweep fails only when an oversize file GROWS
# or a NEW file joins. Growth is the direction the heuristic is actually about —
# a 4,140-line module is not going to be fixed by this test, but it must not
# become 4,300.
#
# Counts were measured on 2026-08-28 against the working tree. Refresh them in a
# deliberate commit if a file legitimately grows; the point is that it takes a
# decision, not silence.
# ─────────────────────────────────────────────────────────────────────────────


#: The line-count threshold from the convention. `> 300`, since the rule says
#: "exceeds ~300 lines".
_MODULE_LINE_THRESHOLD: Final[int] = 300

#: RATCHET — every module already over the threshold, with the count it had when
#: this was written. A file may shrink or leave; it may not grow, and no new file
#: may join.
_OVERSIZE_MODULES: Final[dict[str, int]] = {
    # One sentence per track, and every way it can be true: one job each, and each
    # kind of copy (TASKS R448's rebuilt track the last) adds its own lines.
    # 309 -> 315 (TASKS R528: a track the ripper may have moved after a bad spot)
    # 315 -> 318 (2026-12-29 (TASKS R528, a doubted track's place is settled only where CTDB has it in line with the disc's other tracks): each surface asks `track_place`.)
    "track_proof.py": 318,
    "track_record.py": 305,
    # 315 (2026-12-28, TASKS R479): +12 by `watched`, so a rip that waits on a lookup shows it is alive and can end it. One job, asking AccurateRip about one disc.
    "adapters/accuraterip_db.py": 315,
    # 347 (2026-12-28, TASKS R482, R483, R491): what tells a computer that slept from a window that stopped, and whether another copy is open. One job, this run's own file: who writes it, who reads it, whose lock it is.
    "crash_trace.py": 347,
    # 315 (2026-12-28, TASKS R477, R487): the count stands still while the last album's repair is to be made, or a question of Start's is open. One job, the countdown.
    # 315 -> 324 (R532: what else goes on during the second look)
    "ui/main_window_rip_on_insert.py": 324,
    # New here 2026-12-28 (TASKS R468). Each crossed 300 by one reason of its own and
    # keeps one job: the loop over a pass's tracks now asks about a repair before it
    # reads, and the decision's list of outcomes gained that one.
    # 304 -> 314 (TASKS R448, a track rebuilt from its reads)
    "workers/chase_passes.py": 314,
    # 310 -> 320 (TASKS R448, a track rebuilt from its reads)
    "verified_read_chase.py": 320,
    # 2026-12-27 (TASKS R452): joined at 361. One reader, of one block of lines: the
    # pre-gap re-read, whose `.41` form names a stretch and a fifth ending.
    "pregap_reread.py": 361,
    # 2026-12-16 (TASKS R363): joined at 542, the one list of records a test
    # run's bundle must carry and everything both bundle paths build from it:
    # `gather` (one required keyword per in-memory record, so the two callers
    # cannot drift as they did in R361), `late_records`, the accounting at the
    # foot of SOURCES.txt, and the readers behind UNGRADED.txt (the app log and
    # its rotations, the run's kernel captures, the journal at packing). One
    # job, a run bundle's records; the record's own parsing and wording is
    # `ungraded_record.py`, so the list and the record are not one module.
    # 2026-12-16 (TASKS R377, the owner's decision of that day): crossed 300 at
    # 373 when the rescue learned which holder it may signal: the cancelled
    # rip's own reader, named by its `--diagnostics` record in
    # `/proc/<pid>/cmdline` (`argv_of`, `record_name_in`,
    # `cancelled_reader_only`), and the stop a new rip's Start sends. Cohesive:
    # one job, the post-cancel rescue, its wait and whom it may signal; the
    # signalling itself stays in `drive_control.py`.
    "cancel_rescue.py": 373,
    "run_bundle_records.py": 564,  # 2026-12-28 (TASKS R473): +3, a long log line keeps its end.  # 2026-12-16 (merge of R314-R316 into 0.7.138): the real count after the merge, R315's drive-speed chart in every test bundle beside R375's chase count.  # 2026-12-16 (R375): +2, the chase re-reads counted once in `late_records` and handed to RIPLOGS.txt and UNGRADED.txt alike, so the two records name the same rips.
    # 2026-12-16 (TASKS R363): joined at 513, UNGRADED.txt, what went wrong in a
    # run that no step graded: the app-log and kernel-capture parsers (each
    # never raises), the step and section running at a moment, the grouping by
    # logger and message shape, and the five parts with their bounded lists.
    # Pure, one record; its readers live in `run_bundle_records.py`.
    "ungraded_record.py": 553,  # 2026-12-26 (TASKS R438): +1, the same reader's import.  # 2026-12-23, TASKS R414: +2, the two kinds of activation explained.  # 2026-12-19 (R363, read on the run of 2026-12-18): +11, each app-log group names the section its first line fell in, by the kernel part's rule; the record's own concern.  # 2026-12-16 (R365): +26, each app-log group placed against its step, as the kernel part already was; the record's own concern.
    # 2026-12-16 (TASKS R363, the owner's word of that day): crossed 300 when the
    # count of rip logs learned to name each rip without one, by script line,
    # with the album title or `-D` folder it used and what is known (no folder,
    # a folder without a log, a log the bundle refused). Cohesive: one job, the
    # rips a run made set against the logs its bundle carries; the naming reads
    # the same entries and folders the count does, so splitting it would give
    # the count and its names two homes to disagree in.
    "rip_log_tally.py": 573,  # 2026-12-26 (TASKS R438): -2, its own label pattern moved to `uiscript/step_label.py`.  # 2026-12-21 (R401, the owner's Full acceptance run of 2026-12-19): +85, a rip owes what the overwrite prompt's answer left it: `MadeRip.answer`/`into`, `RipCount.app_cancelled`/`app_replaced` and `folders` net of a Replace, `rips_made` binding each recorded answer to its rip (`_answered`), `by_design_lines`, and `rips_without_log` naming a Replace with the rip whose folder it used. The count stays here; the reading of the record, its rules and its wording moved to `overwrite_answers.py`, which is why the growth is not larger.  # 2026-12-16 (R375, the fork's round 46 lap 1 S16): +30, RIPLOGS.txt says what each count counts: its title, the folder count's heading, the chase re-reads' part (counted in `chase_log_tally.py`), the line naming what it leaves out and why, and `every_rip_without_log`, which adds the chase re-reads that fell short to the rips named without a log. The record's own wording; the counting lives in its own module.
    "ui/dialogs/quiet_presentation.py": 483,  # 2026-12-24, TASKS R346: 540 -> 483, the record of what came forward split out as `front_events.py`.  # 2026-12-23, TASKS R414: +52, whether an activation took the keyboard from another program, from the application state this module already follows.  # 2026-12-16 (R378): +17, the click kept on the window as a Qt property, not by id(window). 2026-12-16 (R365): +13, a tooltip left out of the record of windows coming forward. 2026-12-14 (R346): crossed 300 with the record of windows that come forward (logged, kept for the run's bundle) and the lowering of one shown while another program is in front. Cohesive: windows that must not take focus or the front.
    "ui/settings_groups.py": 328,  # 2026-12-14 (R282): crossed 300 when the four groups became tabs (a page per group, `show_group`, the Goal's mark on a tab title). Cohesive: how Settings' rows are grouped.
    "ui/ripper_picker.py": 314,  # 2026-12-14 (R306): crossed 300 with a Details line under each build's plain sentence. Cohesive: the one window that chooses a cyanrip build.
    "ripper_standing.py": 336,  # 2026-12-14 (R306): +26, the approved build and the build under test each say one plain sentence, their record in `approved_build_details` / `under_review_details`. 2026-12-14 (R281): crossed 300 with `NOT_YET_APPROVED_IN_REPORT`, the one phrase nine messages use for a build no round has approved. Cohesive: what the installed ripper build means, in words.
    # 2026-12-09 (the fork's round 45 lap 9 S11): one table of cyanrip's
    # reworded and new lines, each classified by kind; `.38`'s `.toc` next step
    # joins the open failure's causes, cited and commented as every row is.
    # Splitting the table would give two places to ask what kind a line is.
    # 2026-12-16 (TASKS R372, the fork's round 46 lap 3 S5): crossed 300 at 329
    # with `.39` rebuilt's third end, the person's stop on request, beside the two
    # limits: its kind, where it landed in the record's words, and its words for
    # every surface. One job still: what ended a `-Z` loop that did not converge.
    "reread_limit.py": 329,
    # 2026-12-16 (TASKS R49, the fork's round 46 lap 3 S8): crossed 300 at 307
    # with `/17`'s `times` on each distinct read, read beside the entry it belongs
    # to. One job still: the record's `reads` key.
    "record_reads.py": 307,
    # 394 -> 409 (TASKS R513, R515: what `.42` keeps of a killed rip)
    # 409 -> 424 (2026-12-29, TASKS R525: `.42`'s four new forms, read in written_whole.py and cyanrip_final_tags.py)
    # 424 -> 444 (2026-12-29 (TASKS R527): `.43`'s lines)
    # 444 -> 458 (R527: the refusal of a file that is another's by a link)
    "ripper_line_wordings.py": 458,  # 2026-12-23: +60, the next-step lines under a refused start (`.38`'s two, `.40`'s one) and `.40`'s `cyanrip -I -j` line with what it means here, each with its source, so the user sees them beside the error (the fork's round 47 lap 1 S8).  # 2026-12-16: +15, `.39`'s repeated-stop notice, a stop and never a failure, with its source (R372).
    # 2026-12-05 (TASKS R310): the drive review's pure half, the review built
    # from what was saved and what came back, its stored form validated at the
    # boundary, and the rip report's record of it: one job, read together.
    # Joined 2026-12-05 (TASKS R216, R218): the post-rip step after the format copy gains the extra formats and the playlists; each is its own module (`extra_formats.py`, `playlist.py`) and only the plan fields, the result fields and the two calls are here, so the step keeps one plan and one result.
    # **315 -> 328** (2026-12-07, TASKS R217: the plan carries Opus bitrate and Vorbis quality)
    "drive_review.py": 333,  # 2026-12-28 (TASKS R457): +5, its part, built in `drive_review_speed.py`.  # 2026-12-19 (R391): +5, why the tray's *locked now* is left out of the comparison beside the current speed, and *can lock* kept.
    # 2026-12-05 (TASKS R310): the window's half of the drive review, one
    # concern (notice stale, say once, start the review, save it) in its own
    # mixin rather than in `main_window_drive.py`, already past 1,100 lines.
    # **425 -> 427** (2026-12-17, TASKS R386): the note goes into the status area, a row of its own (`ui/status_notes.py`), and its docstring says so.
    "ui/main_window_drive_review.py": 430,  # 2026-12-28 (TASKS R514): +1, Set up drive shows the review's time as the person's system writes it.  # 2026-12-28 (TASKS R457): +2, the review's part and the report's key for it.
    # **328 -> 334** (2026-12-16, TASKS R318: the plan carries the AAC bitrate and the Output format, so an AAC copy never overwrites an ALAC Output format's `.m4a`)
    "derived_extras.py": 334,
    # Joined 2026-12-04 (TASKS R263): each setup step says its honest range before it starts (`STEP_RANGES_S`, `step_status`): one job still, the drive setup run.
    # **306 -> 371** (2026-12-21, TASKS R404, KDD-53): `run` catches what no step expected (a `PermissionError` on the binary escaped and the window waited for good), records it with its traceback and emits `finished` once, in the exception's own words, with the declarations read before it; the run's own contract, so it stays in the run's module.
    "workers/__init__.py": 335,  # 2026-12-27 (TASKS R444): +47, a worker is held until its thread is over (`_let_go`), half of it the reason. One job still: the life of a worker's thread, started, held, stopped or abandoned.
    "workers/drive_setup_worker.py": 397,  # 2026-12-28 (TASKS R457): +26, the step run last (`speed_check_step.py`), and what a step's range has left.
    # Joined 2026-12-28 (TASKS R457). One job, one speed check: its runs in order, what
    # each may take, and what is put back afterwards. One read is `speed_check_read.py`,
    # the place `speed_check_place.py`, what the reads mean `speed_check_rule.py`.
    # 333 -> 345 (2026-12-29 (TASKS R532, issue #738: a disc scan ends when the drive stops answering, not at 300 s))
    # 345 -> 362 (2026-12-29, R532's review: a drive slow to look at a disc is not read)
    "adapters/speed_check_probe.py": 362,
    # 2026-12-21 (TASKS R404, KDD-53): crossed 300 at 305 when the report learned
    # to name drive setup's kept raw record and the menu that opens its folder
    # (`kept` through `render` and `drive_lines`). One job still, the drive
    # report; keeping and listing the record is `drive_setup_record.py`.
    # 2026-12-24 (TASKS R322, what a drive does when asked for C2): +1.
    "drive_report.py": 320,  # 2026-12-28 (TASKS R457): +12, its line.  # 2026-12-27 (TASKS R452): +2, the C2 answer the CD Read feature declares and the page does not.
    # 2026-12-21 (TASKS R404, KDD-53): crossed 300 at 302 when a read that
    # failed for good learned to end on how to report it. One job still, what
    # a failed disc read does next and says.
    # 302 -> 307 (2026-12-29 (TASKS R532, issue #738: a disc scan ends when the drive stops answering, not at 300 s))
    # 307 -> 309 (2026-12-29, R532's review: a long scan is not tried again)
    "disc_probe_retry.py": 309,
    # 2026-12-27 (TASKS R428): 297 -> 311, `MediaWatcher.generation` and the probe's note that it belongs on a worker thread. One job still: is a disc in the drive, and did that change.
    "drive_media.py": 311,
    # Joined 2026-12-04 (TASKS R263): a run's time per section against its estimate: the estimate's numbers, the actuals, the comparison, its JSON and its table; one job, read back from a filed bundle with nothing else.
    "uiscript/run_timing.py": 393,  # 2026-12-24 (TASKS R172, R194): +9, the estimate's range is handed to the block, not fixed, and the runs its width rests on are named
    # Joined 2026-12-04 (TASKS R263): a waiting swap's countdown for the console (`swap_countdown_line`).
    # **322 -> 355** (2026-12-05, TASKS R277, the owner's word to make the Full acceptance run test everything it can): `swap-disc optional` and `swap-disc back` (the disc the run began with, answered before the tray opens, and another disc reopening it), and the optional swap's own words when the person skips the part. The grammar and the decisions are `disc_swap.py`'s; this is the half that touches the window.
    # **355 -> 374** (2026-12-14, the fork's A, round 45): `swap-disc again`, the
    # census's last disc asked for by name, and the census remembering it.
    "uiscript/disc_roles.py": 407,  # 2026-12-25 (TASKS R434): +7, a fourth thing MusicBrainz can have said of a disc: it lists it, and nobody chose a release.  # 2026-12-19 (TASKS R388, the Full run asks for discs by what they are): joined at 400. The catalogue of needs, each with the five things a person reads (its name, the request, why, the property) and its reason, the owner's two discs, and the facts with how each is known; one job, what the run asks for and how a disc is judged against it. The ledger and the summary are `disc_ledger.py`.
    "uiscript/disc_ledger.py": 347,  # 2026-12-19 (TASKS R388, the Full run asks for discs by what they are): joined at 347. One run's ledger of needs and discs and the summary rendered from the dict it writes into the report (with each fact's name as a person reads it): the two read one shape, so they live together; the catalogue is `disc_roles.py`.
    # 461 -> 465 (2026-12-29, R532's review: the wait starts when the disc has been read)
    "uiscript/disc_swap_verbs.py": 465,  # 2026-12-20 (TASKS R396): +31, a disc put back to end a swap waits for MusicBrainz's question about it in the one wait (`put_back_over`), so its picker or offer is answered by the step that ended on it; the answers themselves are `disc_put_back.py`.  # 2026-12-19 (TASKS R388, the Full run asks for discs by what they are): +56, the one wait `swap-disc` and `next-disc` share (`_wait_for_disc`, with the hooks a census and the loop each pass) and the one tray preflight (`_tray_may_open`), each with why it is shared; the loop's own ask is `disc_loop_verbs.py`.
    # 2026-12-14 (the fork's A, round 45 lap 1 S28): crossed 300 by 25 with
    # `again`, a fifth mode of the one swap grammar, and `again_check` beside
    # `back_check`, its twin. One job, the swap's grammar and its judgement;
    # splitting a mode from the others would give two places to read the grammar.
    "uiscript/disc_swap.py": 325,
    # 2026-12-24 (TASKS R172, R194): crossed 300 when three more long sections got
    # the rig's own ratios to stand in, and a single test's section learned to use
    # those of the section that does the same work. One job, a section's factor.
    # 2026-12-28 (TASKS R467): +31, sections that share a letter are judged together,
    # and a row kept for one of them alone is passed over. Still that one job.
    "uiscript/section_history.py": 344,
    "uiscript/locked_eject.py": 401,  # 2026-12-28 (TASKS R507): +2, the console button's words, beside the prompt that names them.  # 2026-12-28 (TASKS R470): +1, the prompt says to leave the same disc in.  # 2026-12-27 (TASKS R452): +14, `.41`'s stop at a read answered with no disc present, beside the media-change stop, and the drive's word on its tray in it.  # 2026-12-24: +1, the prompt says to leave a tray that opens open.  # 2026-12-23: +83, crossed at 300: `.40`'s `Lock at exit:` read from the rip's output and its clause (the fork's round 47 lap 1 S5 and S20). One job kept whole: what cyanrip printed about the lock, and the step's words from it; the engine is `locked_eject_verbs.py` and the record's reader `locked_eject_record.py`.
    "uiscript/locked_eject_verbs.py": 374,  # 2026-12-28 (TASKS R507): +10, whose words the console shows, X7's or X8's; the steps are `search_eject_verbs.py`.  # 2026-12-23: +2, the press step hands its words the rip's own `Lock at exit:` (round 47 lap 1 S5 and S20); the reader is in `uiscript/locked_eject.py`.  # 2026-12-21 (R402): +8, the press step reads its rip's own record on a helper thread once the rip ends (the words and the reader are the new `locked_eject_record.py`), and waits for it beside the drive probe; one engine, kept whole.  # 2026-12-20 (R397): +40, the press step keeps its rip's worker to read cyanrip's media-change stop once the window lets it go, and watches the app's media poll for ten seconds after the rip (`_watch_tray`) before it asks the drive; one engine, kept whole.  # 2026-12-13 (R347): crossed 300 by 14: the press step waits out its rip on every path, so the step after it never meets a rip; one engine, kept whole.
    # Joined 2026-12-04 (TASKS R263): the one time-left line, its three forms, the countdown, the straight-line projection and the pacer: one job, every progress bar's line; split, the forms could drift apart again, which is what it exists to stop.
    # **334 -> 351** (2026-12-04, TASKS R263): `span_text`, a duration range without a clock, for the Run tests list's lengths, from the same amounts as the line.
    "time_left.py": 351,
    # Joined 2026-11-17, UX review of 0.7.127. Each still one job, so recorded rather than split.
    # `deps/registry.py` (300 -> 310): the dependency table gained `bundled`, the
    # field that lets the launch summary group the Python packages shipped inside
    # Platterpus apart from the tools a user installs (W2); a field of the table
    # belongs in the table. `ui/dialogs/diagnostics_dialog.py` (299 -> 306): the
    # dependency rows read "installed: yes, version: …, minimum met: no" instead
    # of field names, through the tri-state `_yes_no` (W2).
    # **310 -> 313** (2026-12-03, TASKS R201-R203): ffmpeg's description names the image, the de-emphasised copy, the excerpts and the HDCD check it now serves.
    # **313 -> 315** (2026-12-05, TASKS R217: ffmpeg's description names the four new formats and the encoders they need)
    "deps/registry.py": 315,
    # **306 -> 322** (2026-12-21, TASKS R405, KDD-53): the copied text goes through the bundle's own replacement (`paste_redaction.py` holds it) after its bound, and ends by saying what was replaced; the three seams a test passes its own home, host and names list through; and the intro sentence that says home folders and the computer's name are replaced.
    # 326 -> 327 (2026-12-28, TASKS R508: where the app's logs and their copies are, asked of `log_copies` or said in its one place.)
    "ui/dialogs/diagnostics_dialog.py": 327,  # 2026-12-28 (TASKS R473): +3, the copied block keeps its newest problems.  # 2026-12-27 (TASKS R462): +1, where the problem log is.
    # 2026-11-13: the drive profiles' load and save, one job. Two changes of
    # 2026-11-12/13 each added a field it reads and writes (the cache verdict's
    # firmware, `cache_defeat_release`; the one-time hand-over of the old global
    # read offset), and together they took it from under 300 to 301.
    # 2026-12-24 (TASKS R322, what a drive does when asked for C2): +8.
    "drive_profile_store.py": 362,  # 2026-12-28 (TASKS R457): +3, read and written.  # +22 2026-12-24 (TASKS R172, R194): reads and writes the drive's last rips' own speeds, validated at the boundary as the other fields are, so the store's one job; +12 2026-12-03: reads and writes the profile's new fields: declarations, the cache probe and its time, the offset's discs (R152, R163, R250); +16 2026-12-05: reads and writes the profile's stamp and last drive review, validated at the boundary; schema v3 (R310)  # +12 2026-12-03: reads and writes the profile's new fields: declarations, the cache probe and its time, the offset's discs (R152, R163, R250); +16 2026-12-05: reads and writes the profile's stamp and last drive review, validated at the boundary; schema v3 (R310)
    # Joined 2026-11-05 (TASKS R133, the automatic CTDB repair). One job each, so
    # recorded rather than split: the repair's window half (when it starts, the
    # worker it owns, what the user is told, the re-runs after it, the close), and
    # the FLAC rewrite adapter, which gained the killable runner its worker uses.
    # **418 -> 436** (2026-11-11, round 39's G3, the record): a REPAIRED outcome renders the EAC-layout log once more before the report write, with why (log, not trailer) at the call.
    # **436 -> 438** (2026-11-11, round 39's G2, TASKS R138): the worker is handed the AccurateRip client, and its import; the lookup runs on the worker (`ctdb/repair_accuraterip.py`).
    # **438 -> 441** (2026-11-23, TASKS R181): the repair's result goes to `set_ctdb_repair`, so the reconciled line and the Verified column name the repaired track.
    # **441 -> 475** (2026-11-23, R181 follow-up): `_refresh_finished_line`, which rebuilds the finished status line once a repair is confirmed, only while that line is still on screen.
    # **475 -> 519** (2026-12-03, TASKS R201-R203): `_start_reextras`: a repair rewrites the FLACs, so the image and the de-emphasised copy are made again from them, beside the re-made format copy.
    # **519 -> 527** (2026-12-04, TASKS R263): the repair's line says it has no basis for a time left while it runs, and goes when its thread stops.
    # **527 -> 536** (2026-12-07, TASKS R217: the repair's context carries Opus bitrate and Vorbis quality so a re-made copy matches)
    # **391 -> 429** (2026-12-28, TASKS R468): a repair the rip counted on and did not get is told and recorded; the words and the rule are in `ctdb/repair_promise.py`, and what is left here is the window saying it at the three places a repair can end.
    # 409 -> 422 (2026-12-29 (TASKS R528, a doubted track's place is settled only where CTDB has it in line with the disc's other tracks): each surface asks `track_place`.)
    "ui/main_window_ctdb_repair.py": 422,  # 2026-12-28 (TASKS R477): -20, what a repair the rip counted on needs is in `main_window_promised_repair.py` now.  # 2026-12-27 (TASKS R455): +8, a repair clears what was measured from the files it replaced before the report is written.  # 2026-12-27 (TASKS R427): lowered from 540: what is made again after the FLACs change moved to `main_window_remake`, which the cover uses too.  # 2026-12-16 (merge of R318, R213 and R212 into 0.7.138): both, the real count after the merge. TASKS R49 (2026-12-16): +1, the finished line rebuilt after a repair keeps the unreadable tracks a repair did not replace.
    "adapters/flac_rewrite.py": 329,
    # 318 (2026-12-03, TASKS R201-R203): born over 300 by `pcm_digest_of_files` (TASKS R201), the whole-disc image's proof: the tracks' PCM hashed end to end as one stream through the same decoder `_default_hasher` already is, so it lives beside it.
    # **318 -> 322** (2026-12-05, TASKS R217: the lossless list is the transcode adapter's, so ALAC and AIFF are proved bit-identical the day they are made)
    # **322 -> 330** (2026-12-28, TASKS R512: a few files at a time, so each file's outcome is a value put back in the files' order)
    # 330 -> 339 (2026-12-28, TASKS R522: a close ends the programs that check and copy an album)
    "adapters/derived_verify.py": 339,
    # 383 (2026-10-26, TASKS R88, the owner's interim): born over 300. **Kept as one module deliberately**: one job,
    # predicting every name a rip needs and refusing one over 255 bytes. Most of
    # its length is the citation for each thing cyanrip adds that the renderer
    # does not hold (extension, track padding, the log and cue names), which the
    # code conventions ask to be written beside the code.
    # **383 -> 425** (2026-11-16, TASKS R88): each kind of name is held to 255 bytes less the longest ending we add to it (`sibling_names`), so `_measure` takes a limit per extension and `OverlongName` carries it; the endings themselves live in `sibling_names`, not here.
    # 455 -> 470 (R524: the tags the ripped tracks have, shared with the refusal of a shared name)
    "adapters/cyanrip_name_lengths.py": 470,  # 2026-12-28 (TASKS R88, cyanrip's own cut of a long name): +30, which names are still refused when the ripper cuts, and a folder measured apart from a file; the cut itself is `ripper_path_names.py`.
    # 316 (2026-10-26, peer review 2.8): crossed 300 by `_our_release_page`, which
    # takes a release-page URL from the answer only when it is one of ours. One
    # job still: read the releases answer into what the update offer shows.
    "update_check.py": 316,
    # 344 (2026-11-03, review C4 of the 0.7.117 Full run): born over 300. **Kept as one module
    # deliberately**: one job, reading a derived file's tags, pictures and length without a tool,
    # for the three containers the transcode adapter writes (MP3, WavPack, WAV). Each reader is a
    # few dozen lines beside the one dataclass and dispatch they share; split, each file would
    # restate the bounds and the never-raises contract its property test holds.
    "derived_metadata.py": 344,
    # 299 -> 331 on 2026-10-06, crossing the heuristic with the maintainer's
    # narrowing of `expect-album-audit`. **Kept as one module deliberately**: it is
    # one pure grader per artifact verb (album audit, AccurateRip, CTDB, settling),
    # and the growth is the album-audit grader learning to name the one warning it
    # expects. The rule deciding WHEN that warning is expected is a separate
    # concern and went to its own module (`uiscript/expected_warnings.py`) instead.
    # **331 -> 330** (2026-10-21, TASKS R13): the data-track test now asks `data_tracks.is_data_track` instead of restating the substring.
    # **330 -> 359** (2026-10-26, run C): `derived_verification_refusal`, the one predicate `expect-derived-output` and `expect-verification` share for a derived verification that did not run, beside `settle_state` which both already share.
    # **359 -> 364** (2026-11-03, TASKS R66): `grade_accuraterip` words each AccurateRip state through `accuracy_grading.STATE_WORDS`, so a frame-450-only match reads "frame 450 only", not `offset-variant`.
    # **364 -> 328** (2026-11-03, review A3/C1 of the 0.7.117 Full run): lowered: `grade_ctdb` moved to `uiscript/record_grading.py`, beside the other graders that read a verdict the report computed; `derived_verification_refusal` refuses a derived gate that ran and FAILED.
    # **328 -> 345** (2026-11-16, TASKS R59 (a), the owner's word "4. a"): `grade_album_audit` excuses the completion check's ripping-error warning when it is that check's only finding and `expected_warnings.expected_ripping_error_warning` places the tally on replaced reads; the rule lives there, only the excusing is here.
    "uiscript/artifact_grading.py": 338,  # 2026-12-09 (R73): -7, `_track_ar_state` delegates to `verdict.track_accuraterip_state`.
    # **296 -> 310** (2026-11-04, TASKS R123, the track-3 script): crossed the heuristic by a FIXUP_ATOM count on each track record and the log's `Cache probe:` value on each rip record, the two facts the fork's round 37 lap 7 S11 asks every track-3 rip to carry. They belong to the record this module defines; the per-condition comparison is its own module, `condition_grading.py`.
    "uiscript/accuracy_grading.py": 310,
    # 285 -> 336 on 2026-10-19, crossing the heuristic with P1 of the
    # claude-code-skills audit check. **Kept as one module deliberately**: the
    # weight behind a match (`best_confidence`, `outvoted`) and its one wording
    # (`minority_match_sentence`) are part of the verdict this module computes,
    # and splitting them out would put the definition of a trustworthy match in
    # two files.
    # **336 -> 345** (2026-10-20): a CTDB no-match now carries the entries' weights, which the 2026-10-20 Full run's report showed it dropping.
    # **345 -> 370** (2026-10-21, TASKS R13): the not-whole-disc refusal names an Enhanced CD's data track instead of calling the rip partial. It is that refusal's own sentence, so it stays with it.
    # **345 -> 350** (2026-10-21, TASKS R43): per-track CTDB results. The new logic lives in its own modules (`ctdb/sweep.py`, `ctdb/matching.py`, `ctdb/track_wording.py`); this file only carries the result to its readers.
    # **-> 375** (2026-10-21): the entries above landed together on one branch.
    # **350 -> 381** (2026-10-21, TASKS R43): the whole-disc offset sweep: a match names its offset and a no-match the range tried; the sweep itself is in `ctdb/sweep.py` and the matching in `ctdb/matching.py`.
    # **-> 406** (2026-10-21): the entries above landed together on one branch.
    # **406 -> 447** (2026-10-26, TASKS R43, the CTDB localisation): the result carries `localisation`, and the verify makes the second, lazy decode pass that feeds it and hangs each track's located samples on the track before the sentence is worded. The arithmetic lives in `ctdb/localise.py`, `ctdb/verify_parity.py`, `ctdb/syndromes.py` and `ctdb/rs_decode.py`; this is where the verify meets it.
    # **447 -> 461** (2026-11-04, TASKS R43, the CTDB repair): the result keeps the lookup's `entries`, every measured whole-disc CRC by offset (`disc_crcs`) and the `repair` record, which is what a repair reads and the report writes. The repair itself is `ctdb/repair*.py`.
    # **461 -> 468** (2026-11-05, TASKS R133, the automatic CTDB repair): `after_repair`, the verify run again on the repaired files, beside the read's verdict.
    # **468 -> 478** (2026-12-05, TASKS R204, Check an old rip): `verify_rip` takes a known TOC and a PCM factory, so a whole-disc image's tracks are checked without a TOC built from one file per track; the check itself lives in `old_rip/`.
    # **478 -> 472** (2026-12-28, TASKS R512): the decoding is `decode_ahead.py`'s.
    "ctdb/verify.py": 472,
    # 299 -> 306 on 2026-10-20, crossing the heuristic. **One job, kept as one
    # module**: replacing home paths at export. The 2026-10-20 Full run left the
    # owner's username in a filed bundle, because a JSON ``\n`` escape sits
    # directly before the path; the escape-aware start that fixes it is shared by
    # every boundary here and in `export_identity`, and must stay beside them.
    # **306 -> 367** (2026-10-26, the 2026-10-22 11:45 UTC Full run exported the rig's home folder in the verified-read chase's record): `CHASE_RECORD`, `EMBEDDED_LOG` and `redact_chase_record`, which redact around a record's embedded signed logs, and the branch in `redact_member` that uses it. One redaction for the export and the filing tool, so it lives where both already look.
    # **367 -> 378** (2026-12-19, TASKS R392, a stop-file path in cyanrip's signed log named the home): `names_a_home`, asked of `redact_text` itself, so the argv chokepoint's refusal of a home folder and the export's redaction of one cannot disagree about what a home folder is. It belongs beside the patterns it reads.
    # **378 -> 426** (2026-12-21, TASKS R407): a drive's serial masked by the same redaction every route calls (the bundle, Copy diagnostics, the filing tool), so they cannot disagree about it. The finding and masking are `drive_serial.py`; what is here is the `serials` seam on `redact_all`, `redact_chase_record` and `redact_member`, the count on `Redacted` and `Redaction`, and the one rule that belongs beside the signed-member rule: a signed member's serial is masked all the same, and said to break its check.
    "export_redaction.py": 426,
    # 352 lines on arrival (2026-10-14, TASKS R9). **One job, kept as one module**:
    # what became of each ripper invocation's `--diagnostics` record. Its two
    # halves are one fact seen from two places: the worker keeping the securing
    # pass's record (or saying why not) and the session bundle reading that
    # answer back out of the reports. Split, the states and the sentences a
    # reader sees would live in one file and the code that writes them in another.
    # **352 -> 356** (2026-11-03, TASKS R64): `RecordFate.ending`, the kept securing-pass record read back, so its exit status can sit beside the one we reaped; the pair itself is `securing_exit.py`.
    # **356 -> 377** (2026-11-30, TASKS R251, the fork's round 43 lap 5 S13): a missing securing-pass record whose folder was KEPT, because the reader had not let go of the drive, names the folder; the reason belongs with the other reasons it is chosen among.
    "record_fate.py": 377,
    # 380 lines on arrival (2026-11-23, UX review of 0.7.127 V2/A3, TASKS R181). **One job, kept as one
    # module**: the one line that says which of AccurateRip and CTDB decides a rip, and why. Every case
    # (a rejected track CTDB matches, a confirmed or unconfirmed repair, the CTDB note, a disc only CTDB
    # knows) is a clause of one sentence with one level, so splitting the cases would split the sentence.
    # 380 -> 384 (2026-12-29 (TASKS R528, a doubted track's place is settled only where CTDB has it in line with the disc's other tracks): each surface asks `track_place`.)
    "reconciled_verdict.py": 384,
    # 422 lines on arrival (2026-10-21, the timed rip). **One job, kept as one
    # module**: install one cyanrip fork build, for the two callers that do it
    # (`--install-ripper` and the `install-ripper` script verb). Resolving what
    # a caller asked for, the preamble, driving the step engine, recording each
    # command and the closing sentence are the steps of that one job, moved out
    # of `app.main` together so neither caller restates any of them; most of
    # the length is the reasoning each decision carried with it from there.
    "deps/ripper_install.py": 422,
    # 333 lines on arrival (2026-10-14, TASKS R10). **One job, kept as one module**:
    # read each cyanrip log's `Gaps:` block and compare the rips of one disc. The
    # parse, the comparison and the one sentence that names each differing track
    # belong together; most of the length is the docstring saying why the answer
    # is gathered rather than graded and what the floor refuses.
    # **333 -> 421** (2026-10-26, the fork's round 36 lap 8 S11): a pregap the log calls unknown is read as a reading that disagrees with a number, where it used to set the whole log aside. The unknown line's pattern, the reading's `unknown_notes`, the difference's `notes`, the sort that puts unknown last, and the docstring saying why; still one job, the same comparison.
    # **421 -> 436** (2026-11-04, the fork's round 38 lap 1, `.29` proposed): an undecided pre-gap's two bounds (S8) join the unknown track's note; still unknown, never a number compared.
    # **436 -> 449** (2026-11-04): `.29`'s `Gaps:` row for an undecided pregap, `pregap of track N: A or B frames (undecided)` (the fork's round 38 lap 3 S4), read as unknown rather than making the whole list unreadable.
    # **449 -> 457** (2026-12-09, the fork's round 45 lap 9 S9): `.38`'s `Pregap re-read:` line, read by `pregap_reread.py`; the grader's note for an unknown pre-gap names what the re-read came to.
    "uiscript/pregap_grading.py": 457,
    # 356 lines on 2026-09-14, crossing the ~300 heuristic with round 18's rename.
    # **Kept as one module deliberately.** The heuristic asks whether a file is
    # doing more than one job, and this one is not: it is the script run report —
    # the outcome vocabulary, one step's record, the run's record, and the one
    # rendering of them. Splitting the vocabulary from the record it annotates would
    # put the CONCEPT mapping in one file and the enum it maps in another, which is
    # precisely the two-places-one-fact shape this round was called to fix.
    # Most of the growth is comment: the swapped tokens carry their concept and the
    # reason inline, because a reader who meets `SKIPPED` in a transcript has no
    # other way to learn it changed meaning.
    # 356 -> 363 on 2026-09-14 (+7): the tier/label fields on StepRecord, with the
    # note saying they arrive before their users on purpose.
    # 363 -> 428 on 2026-09-14 (+65): tier 4. `VERDICTS` (which outcomes are a
    # claim about the subject rather than a statement about the run),
    # `StepRecord.structural`, `RunReport.sweep_only`, and the render branch that
    # stops a sweep-only run saying "all checks passed". **Still one job**, and the
    # same argument as above with more force: `sweep_only` is a question about the
    # record, asked of the outcome vocabulary, answered for the renderer. Those
    # three already live here and a split would make the sweep rule a fact held in
    # two files that must agree. Roughly two thirds of the +65 is comment, because
    # every one of these encodes a decision the fork and we made jointly and a
    # reader needs the reason, not the mechanics.
    # **428 -> 464** (2026-09-24): `run_size` and `counts_as_evidence` in the report, the not-evidence banner, and `ok` forgiving ONLY size-declined steps.
    # **464 -> 469** (2026-09-27, TASKS `report.json` drops the acceptance script's source): the source cap's comment now says what it was sized against and which test holds it to the shipped scripts, replacing the claim that it "only ever fires on an accident".
    # **469 -> 462** (2026-09-30, the unsafe verbs removed on the maintainer's ruling): lowered: `used_unsafe`, its banner and the `used_unsafe_verbs` report key went with the verbs.
    # **462 -> 489** (2026-10-05, TASKS "a run stopped by one step prints that step's whole text twice"): `StepRecord.headline`, the failed step's first line with the rest counted, which `abort-if-failed` quotes instead of the whole detail. It is a question about one step's record, so it lives on the record; most of it is the docstring giving the run that printed one failure three times.
    # **489 -> 536** (2026-10-06, TASKS "Permutations the acceptance test still does not run" (a), KDD-41 C4): `UNREACHABLE` made understood by the verdict surfaces now that a verb emits it. `ok` forgives it as it forgives a run size's declines, `unreachable` counts it, the RESULT line and the JSON (`unreachable_lines`) name it. It is the meaning of the run's own verdict, so it lives with the verdict; most of the growth is the docstring saying why a forgiven step is not a checked one.
    # **536 -> 543** (2026-10-06, TASKS D6 "The acceptance run's overall estimate"): `RunReport.estimate`, in the transcript's head and the JSON, beside the run size it depends on.
    # **543 -> 561** (2026-11-23, TASKS R188): `RunReport.test_name` and `blocks`, the pre-built test a run is and the blocks it ran, in the transcript head and the JSON, and `counts_as_evidence` read from size AND test, so a Full-size run of the Quick check is never read as the Full run. It is the meaning of the run's own verdict, so it lives with the verdict.
    # **561 -> 568** (2026-12-04, TASKS R260): `StepRecord.declined_by_census`, the steps of a Disc census the person ended, forgiven by `ok` beside a size's declined steps; the census itself is `uiscript/disc_swap.py` and `step_holds.py`.
    # **568 -> 594** (2026-12-04, TASKS R263): the run's estimate as numbers (`estimates`), each step's `ended_at`, and the comparison in the JSON (`timing`) and at the foot of the transcript.
    # **594 -> 607** (2026-12-04, TASKS R266): `RunReport._reads_the_drive`, so a Disc census that read the drive (a device `cyanrip` step, `record-*` steps) is not taken for a run with nothing to send. It is part of the predicate that decides whether a run's archive is made, so it lives with it.
    # **607 -> 608** (2026-12-14, the fork's Q): a `cyanrip-alongside` line counts as a drive measurement, as a `cyanrip` line does.
    # 636 -> 644 (a test cut short gets its file to send, TASKS R510)
    "uiscript/report.py": 655,  # 2026-12-28 (TASKS R165): +11, a run's results by section, in the report and the transcript.  # 2026-12-26 (TASKS R436, R438): +8, `folder_moves` in the report and the transcript's tail; the verb read without its run's label.  # 2026-12-24 (TASKS R419, a run whose drive has gone): +6, `stopped_for_drive`, so such a run's bundle is always packed.  # 2026-12-19 (TASKS R388, the Full run asks for discs by what they are): +14, the report's `discs` field (which disc filled which need) in the record, the JSON and the transcript's foot; the summary's words are `disc_ledger.py`'s.
    # **308 -> 314** (2026-09-24, the sweep that retired the old ripper's name): comments now name the old ripper by its role rather than its name, which reflowed a few lines.
    # **314 -> 322** (2026-09-26): the drive-name normaliser's separator pattern became linear, and its comment says why the lookbehind is load-bearing (docs/testing.md §5.bu).
    # **322 -> 339** (2026-10-21, TASKS P2 #6, the owner's known-fixes item 11): `lookup_entry` names the row a drive matched, and `lookup` delegates to it, so the offset the app applies and the offset the report checks come from one rule.
    "adapters/accuraterip_offsets.py": 339,
    "adapters/accuraterip_offsets_data.py": 388,
    # **372 -> 378** (2026-09-29): a cache probe our cancel ended returns no measurement
    # and records no tool failure (`killable.was_cancelled`).
    # **378 -> 388** (2026-10-06, round 30's closing run: a head-only cut of a tool's output, swept): the saved cd-paranoia output keeps head and tail (`diagnostics.bounded_output`), and the comment says why: the verdict is the last thing it prints, and the 2,000-character cut dropped it.
    # **388 -> 409** (2026-10-29, TASKS R97): the probe runs in a folder of its own, so `probe_cache_defeat` wraps the old body (`_probe`) and returns the tool's log; the folder handling itself lives in `adapters/cache_probe_folder.py`.
    # **409 -> 446** (2026-11-25, the owner's log): a probe killed from outside
    # (exit 137, SIGKILL through the wrapper) says it was stopped, not that its
    # report was unrecognised; `_killing_signal` and its wording.
    # **446 -> 458** (2026-12-05, TASKS R245): `active_probe_groups`, the running check's process groups, which freeing a drive spares.
    "adapters/cache_probe.py": 458,
    # **566 -> 567** (2026-09-24, the sweep that retired the old ripper's name): comments now name the old ripper by its role rather than its name, which reflowed a few lines.
    # **567 -> 635** (2026-10-26, peer review 2.8): the manifest is a server's answer: `_manifest_images` (any shape is no images, never an exception), `image_url_is_ours` (only the archive's own http(s) hosts are fetched) and `MAX_EXTRA_IMAGES`; all three belong beside the one function that reads the manifest.
    # **635 -> 660** (2026-12-05, TASKS R210): each embed takes its picture from `cover_resize.embed_source` under the size limit and removes the resized copy after; `CoverArtResult.embed_resized` and the message's note. The resize itself is `cover_resize.py`.
    "adapters/cover_art.py": 755,  # 2026-12-28 (TASKS R512): -74, the archive's list of a release's pictures, read and walked, is `cover_list.py`.  # 2026-12-27 (TASKS R427): +36, `fetch_for_rip` split out of `apply_cover_art`, so a second request for a finished rip's cover is the same request; and a picture already in the folder can be left alone.  # 2026-12-24 (TASKS R425): +84, a failed cover request is asked again: the body read in pieces so a repeat can be given up and a cut-short one noticed, `_get`, and how often it was asked for on the result (`_note_tries`); when to ask again is `cover_retry.py`.  # 2026-12-16: 686 -> 709, R209: `fetch_archive_image`, one Cover Art Archive image by the link CTDB named, refused unless it is the archive's; the checked fetch it shares with the front-cover fetch became `_fetch_checked`. 2026-12-14: 660 -> 686, R350: the 500-pixel preview fetch the disc panel shows before the rip.
    # **332 -> 339** (2026-09-28, the Full run's five 2-of-14 rips that said "not in CTDB"): comment only. The 404 note said partial-track rips reach this lookup; they no longer do, and it now says where they stop and why.
    # **339 -> 358** (2026-10-21, TASKS R43): `parse_track_crcs`, all-or-nothing, so one unreadable token no longer slides later per-track CRCs onto the wrong track; parsing the response belongs in the adapter.
    # **358 -> 395** (2026-10-26, TASKS R43, the CTDB localisation): `CtdbEntry` keeps the parity URL, the `syndrome` words and the stride the lookup publishes, and the client gains `fetch_parity` (a concrete default on the ABC, so no test fake reaches the network). Fetching and validating the record is `adapters/ctdb_parity.py`; the entry and the client seam belong here.
    "adapters/ctdb_client.py": 416,  # 2026-12-28 (TASKS R479): +19, `watched`, so a rip that waits on a lookup shows it is alive and can end it.  # 2026-12-16: 395 -> 397, an answer naming an unknown XML encoding raised LookupError past `parse_lookup_response`; now its CtdbLookupError, with why.
    # --- The 2026-09-09 log-verification race: eight files, one defect ------
    #
    # A cancelled rip's log was read 6.1 s before the ripper finished writing
    # it, and three archival surfaces published the absence as a finding:
    # `ripper_log_verification: "failed"` in the report, `health_status: null`
    # beside it, and an EAC-compatible log reading "Conclusive status report :
    # absent" over a rip whose end-of-rip summary is six lines long. The log on
    # disk was complete and correctly signed throughout. The process we signal
    # is the host-side Distrobox wrapper; the process that writes the log lives
    # in the container and outlives it.
    #
    # The bumps below are all that one fix. Each entry says what its file took
    # on and why that file rather than another; the new code that is genuinely
    # its own concern went into a NEW focused module, `ripper_log_settle.py`,
    # rather than into any of them.
    # +37 (2026-09-05): the `-j` diagnostics flag and the paragraph explaining
    # why it is the ONLY artifact for an argv-refused run, why it was added
    # after the acceptance run rather than before, and the two places its
    # existence was verified. A flag added silently is how `-V` happened.
    # 1439 -> 1501 (2026-09-06): assert_output_paths_stay_put, the argv
    # chokepoint's third guard. It lives in this file rather than beside it so
    # every route to the ripper inherits it -- the same reason the numeric and
    # metadata guards are called from there -- and most of the growth is the
    # docstring recording that no input route can currently reach it, which is
    # what stops a future reader deleting it as dead.
    # **1544 -> 1567 on 2026-09-07**, for making a SKIPPED `-t` range check
    # visible. The guard is conditional on the disc's track total and two UI
    # callers can pass None, so an unknown count skipped it silently — on the one
    # path where an out-of-range `-t` costs the whole rip. The addition is a log
    # line plus the paragraph saying why it is a log line and not a refusal, and
    # it belongs beside the guard it describes: a warning about a check, in a
    # different file from the check, is the split that makes the next reader
    # believe the check is unconditional.
    # **1567 -> 1577 on 2026-09-10** (log-verification race, above): the
    # `writer_finished` keyword forwarded to the classifier, plus the
    # paragraph saying why this class must FORWARD the caller's declaration
    # rather than re-derive it: a second opinion about one fact is the shape
    # `CLAUDE.md` names as guaranteed to drift, and here both opinions
    # produce a `LogVerification`, so the drift would be invisible.
    # 2026-09-25: errors="replace" on the text-mode pipe (a byte that was not UTF-8 raised and ended the read); tests/test_inbound_text.py sweeps it.
    # **1578 -> 1594** (2026-09-25, D14: control characters in the tag-only fields are replaced, and the report says so): the chokepoint applies `tag_hygiene` and logs each replacement.
    # **1594 -> 1638** (2026-09-25, TASKS `conv.argv-range`): `_tracks_on_disc` range-checks `-l` against the disc, which cyanrip enforces by refusing the whole rip. It belongs beside `_disc_position` and the `-t` check in `_metadata_args`, which are the same kind of guard.
    # **1638 -> 1640** (2026-09-25, the property-test batches): an unknown `%{…}` token's brace becomes a paren, so it cannot reach cyanrip as an unterminated `{` (TASKS `fuzz:adapters.cyanrip_backend.scheme_from_template`).
    # **1640 -> 1670** (2026-09-25, D18: `%N`/`%M` work everywhere): the disc position is checked once and fills in `%N`/`%M` as well as `-c`, so a folder name cannot disagree with the tags; `_disc_args` folded into `_disc_position`, keeping its reasoning.
    # 1670 -> 1757 on 2026-09-28 (review R4, R5): `_path_schemes` builds `-D`/`-F` for the argv and `album_folder_scheme` hands the overwrite guard the same `-D`, with `predicted_album_folder` rendering it from the album-level tags cyanrip fills in (cited). The guard predicted from the disc template as disc 1 of 1 and missed finished rips; one computation beside the argv is the fix, and cyanrip's rendering rules belong in its adapter.
    # 1757 -> 1772 on 2026-09-28: cyanrip's documented `-D` default and its rendering for our rip, which the overwrite guard predicts for a folder-less template (review Q5).
    # **1772 -> 1782** (2026-09-28, `-Z` that `-r` cannot satisfy): the `-r` the argv carries goes through `cyanrip_cli.retries_flag_value`, the one mapping the validator and the rip worker also use to predict it; the comment says why it is not an inline `if`.
    # **1782 -> 1841** (2026-09-28, `-Z` that `-r` cannot satisfy): `assert_secure_reread_can_converge`, called from the argv chokepoint beside the range check it sits next to, and `_last_int_value`, which reads a flag the way genopt applies it (the last occurrence). The rule is `cyanrip_cli.secure_reread_problem`; this is the argv reader and its reasons.
    # **1841 -> 1839** (2026-09-30): the `-G` comment corrected (it only stops embedding; `-U` gates the cover-art lookup line) in two fewer lines.
    # **1839 -> 1852** (2026-09-30, round 30): `-U` on every rip, with the fork's measurement that it changes one log line and no checksum (their lap 5 S15); and the `-f` notes corrected: cyanrip HAS an AccurateRip offset finder (`cyanrip@174a134:src/cyanrip_main.c:594-692`), what it lacks is a measurement against a known offset, which acceptance section O now takes. The history of the scraped-0 bug stays, because it is why `find_offset` is still unimplemented.
    # **1852 -> 1845** (2026-10-07, the inert Re-compress FLACs setting removed on the maintainer's ruling): lowered: `produces_max_compression_flac()` went with the step it gated.
    # **1845 -> 1852** (2026-10-07, the maintainer's -W ruling): every rip passes `-W`, with the six-line why (cyanrip's default de-emphasis, the cue's FLAGS PRE, stock accepts it).
    # **1852 -> 1857** (2026-10-13, the fork's round 32 lap 5 S11): the record flag is `DIAGNOSTICS_FLAG` from `diagnostics_record`, the one home of its spelling, now `--diagnostics` because the fork's `.23` refuses `-j`; four lines say why, beside the flag.
    # **1857 -> 1877** (2026-10-14, the fork's round 32 lap 9 S9): `consumer_args_for_build` and `diagnostics_args`, the argv words every rip sends, so a script's `(consumer)` / `(diagnostics)` and the rip argv builder send the same words under the same gate instead of each spelling the flag. They live beside `consumer_tag_for_build` and `diagnostics_record_name`, which they wrap.
    # **1877 -> 1908** (2026-10-16, TASKS R20 part 2, round 35): `--prefer-disc-isrc` through the argv chokepoint, gated on the build tag beside `--consumer`'s gate.
    # **1908 -> 1909** (2026-10-19): the `find_offset` note says section O has passed on the rig since 2026-10-07 (docs audit).
    # **1909 -> 1943** (2026-10-19, TASKS R30): `diagnostics_args_for_build`, the gate that keeps `--diagnostics` off stock cyanrip, beside `consumer_args_for_build` and `prefer_disc_isrc_args_for_build`, the two gates it joins; its docstring says why it keys on the fork's ID and why an unread banner still gets the flag.
    # **1943 -> 1946** (2026-10-20, round 35, the fork's exit classes from release 36): the banner's build tag is read once in `rip()` and handed to the `RipHandle` as well as the argv gate.
    # **1946 -> 1976** (2026-10-26, round 36 lap 7 S3): `--prefer-accuraterip-match` through the argv chokepoint on every rip, gated on the build tag beside `--prefer-disc-isrc`'s gate.
    # **1976 -> 1983** (2026-10-26, peer review 2.7): the album YEAR is refused when it is `.` or `..`, because `%y` (cyanrip's `{date}`) puts it in the path verbatim; `path_reference_issue` is the directory-reference half of `path_segment_issue`, called by the argv chokepoint and the track table.
    # **1983 -> 1998** (2026-10-26, TASKS R88, the owner's interim): the argv chokepoint calls `cyanrip_name_lengths.assert_names_fit`, so no route to the ripper skips the name-length check; the check itself lives in its own module.
    # **1998 -> 1999** (2026-10-27, external review item 3.3): `encoding="utf-8"` on each text-mode subprocess pipe, so the child's bytes are decoded as UTF-8 under any locale; one keyword per call, swept by `tests/test_inbound_text.py`.
    # **1999 -> 2026** (2026-11-05, the rig's overlapping `cyanrip -I`): `version()` runs in the version probe's own killable slot (`slot="version"` through `_run`), and stops on `ProbeCancelled` rather than trying the next flag in a child the cancel did not cover.
    # **2026 -> 2037** (2026-11-11, round 39, `.31`): `reread_until_accuraterip` threaded through `rip` and `_build_rip_argv` to its own module's range, `-Z` rule and gate, as `reread_time_limit_s` is; the words live in `reread_until_accuraterip_args.py`.
    # **2037 -> 2087** (2026-11-25, TASKS R150, PLANNING KDD-50: Set up drive measures the offset with cyanrip's `-f`): `find_offset` and `offset_search_detail`, which run the search in its own slot and say how many tracks agreed, and the cancel that stops it; the old "deliberately not implemented" note is gone.
    # **2104 -> 2123** (2026-12-03, our round 44 lap 4 S10): `overwrite_existing` and `lock_tray` threaded through `rip` and `_build_rip_argv` to their own module's gates, and the chokepoint's refusal of `--read-c2`; the words live in `drive_flags_args.py`.
    # **2123 -> 2130** (2026-12-03, round 44 lap 4 fix (a)): `offset_search_args`, the offset search's argv in one home, read by `find_offset` and by the consumer contract's emitter, which omitted `-f`.
    # 2129 -> 2166 (R524: the 0 a short disc's track number is sent with, and the refusal of a shared name)
    # 2166 -> 2202 (2026-12-29 (TASKS R532, issue #738: a disc scan ends when the drive stops answering, not at 300 s))
    # 2202 -> 2210 (2026-12-29, R532's review: a cancel between two looks, a foreseen refusal, output kept)
    "adapters/cyanrip_backend.py": 2210,  # 2026-12-28 (TASKS R338): -78, the colon net is down: hardware showed cyanrip writes a real colon.  # 2026-12-28 (TASKS R88, cyanrip's own cut of a long name): +20, the ripper's version, not only its build tag, reaches the argv builder's name check, and the folder prediction is asked for with or without the cut.  # 2026-12-28 (TASKS R473): +5, a failed call's log line keeps its end.  # 2026-12-24 (TASKS R431, the *Disc template* that no rip read is gone): -2.  # 2026-12-23: +4, a strict call that fails says cyanrip's error and its next steps, not its first line alone (round 47 lap 1 S8).  # 2026-12-16 (TASKS R49, Stop this track on cyanrip .39's --stop-track-file): +11, the rip's stop file through the builder and rip() to its gate module, beside --lock-tray's.  # 2026-12-16, TASKS R213: 2136 -> 2144, the classical work tags join the `-t` blob at the chokepoint, with where cyanrip keeps and upper-cases them. +2 2026-12-14 (the fork's T3, round 45): the rip argv chokepoint refuses `--stop-disc-at-exit` (`assert_no_stop_disc_at_exit`), imported and called beside the other drive-test flags' refusals. +17 2026-12-03: read_drive_declarations and cache_analysis_probe delegate to their own modules, and cancel_setup stops the declarations probe (R152, R151); (2026-12-09, the fork's round 45 lap 9 S10): the rip argv chokepoint refuses `.38`'s `--measure-accurate-stream`; the refusal lives in `drive_flags_args.py`.  # 2026-12-28 (TASKS R457): +25, `check_read_speed` hands on to `speed_check_probe.py`, and `cancel_setup` stops it.
    # **524 -> 534** (2026-10-19, TASKS D2, `disallow_any_generics` retired): the module's two raw-JSON aliases, `_MbObject` / `_MbArray`, and the comment saying why their values are `Any`; naming them took the module off the opt-out list.
    # **534 -> 618** (2026-10-26, peer review 2.8): `_text`/`_as_dict`/`_as_list` coerce every value taken from the answer and bound it at `MAX_TEXT_CHARS`, and `_MALFORMED`/`_parsed`/`_release_detail` turn a payload of the wrong shape into the documented `MusicBrainzQueryError`; the adapter is the one place that reads the answer.
    # **618 -> 624** (2026-11-03, TASKS R89): `MB_HOST` and the constructor's `set_hostname(MB_HOST, use_https=True)`, the premise of accepting musicbrainzngs' uncapped read; it must sit where the library is configured, and the reasoning lives in `docs/dependency-contracts.md`.
    # **624 -> 789** (2026-12-05, TASKS R207, find the release by hand): `search_releases` and `releases_by_barcode` on the ABC (non-abstract, raising the documented error) and on `MusicBrainzNgsImpl`, the digits-only barcode query checked at the call, `_parsed_search`, and `_MB_CALL_LOCK`, which serialises every MusicBrainz call now that two worker threads make them; every MusicBrainz call lives in this adapter (Critical rules 1 and 5), so this is where they belong.
    # **789 -> 876** (2026-12-16, TASKS R213: the release fetch asks for the work relationships, and each movement's parent work is asked for its parts once, bounded by a cap and the first failure, through this one adapter as Critical rule #5 requires)
    "adapters/musicbrainz_client.py": 876,
    # **585 -> 594 on 2026-09-10** (log-verification race, above): the same
    # keyword on the ABC, where it belongs: any ripper that writes its
    # signature last has the window, so this is a property of the SEAM and
    # not of cyanrip.
    # **594 -> 641 on 2026-09-28** (the script `cyanrip` verb's `-D` landed outside
    # the session): `run_capture` takes the `cwd` a WRITING child needs, and
    # `_raise_if_cwd_failed` reports a folder it could not enter as the folder —
    # `Popen` raises the same type for it as for a missing binary. It is the shared
    # spawn seam every probe uses, so the parameter belongs here, not in a caller.
    # **641 -> 663** (2026-09-29, the round-29 Full run): `ProbeCancelled` and the
    # branch that records a probe our own cancel ended as ours, an `info`, where it was a
    # `deps.command_failed` warning every rip report of the session carried.
    # **663 -> 664** (2026-09-30): `supports_offset_detection` said cyanrip has no AccurateRip offset finder; it has one (`-f`), not yet proved against a known offset.
    # **664 -> 680** (2026-10-05, the fork's round 30 lap 9 S28): `RipHandle.pid`, and `terminate()` returns the process group it signalled, so the worker can record what its one SIGTERM reached; the handle is the only thing that knows which group `_kill_group` actually hit.
    # **680 -> 705** (2026-10-05, the fork's round 30 lap 9 S28, the reap's door): `RipHandle.kill`, SIGKILL alone with a bounded wait, for a ripper that already had our one SIGTERM, where `cancel()` would have sent it a second. Beside `cancel()`, whose bounded-wait shape it shares.
    # **705 -> 698** (2026-10-07, the inert Re-compress FLACs setting removed on the maintainer's ruling): lowered: the `produces_max_compression_flac()` capability went with the re-compress, its only reader; a two-line note says so.
    # **698 -> 701** (2026-10-16, TASKS R20 part 2, round 35): the `prefer_disc_isrc` keyword on the ABC, where every ripper's options are declared.
    # **701 -> 703** (2026-10-19): `supports_offset_detection`'s docstring says the same (docs audit).
    # **703 -> 710** (2026-10-20, round 35, the fork's exit classes from release 36): `RipHandle.build_tag`, the banner read at spawn, so the worker reads the exit code by the build that ran.
    # **710 -> 731** (2026-11-03, TASKS R117, records that reached no reader): `ripper_sentence`, so a failed probe's `deps.command_failed` message leads with the ripper's own sentence, judged by the parser's `is_ripper_error_line`; it sits beside `run_capture`, the one site that records the failure.
    # **731 -> 777** (2026-11-05, the rig's overlapping `cyanrip -I`): one killable slot per logical operation — `RIPPER_VERSION_PROBE` beside `INFO_PROBE`, `cancel_ripper_version_probe`, and `run_capture`'s `slot` selector read at call time — with why the shared slot was a defect; it sits beside `run_capture`, the one site that runs the probes.
    # **777 -> 782** (2026-11-11, round 39): the ABC's `reread_time_limit_s`, documented where every backend reads its contract.
    # **782 -> 786** (2026-11-11, round 39, `.31`): the ABC's `rip` takes `reread_until_accuraterip`, with one sentence of its contract.
    # **786 -> 798** (2026-11-25, TASKS R150, PLANNING KDD-50: Set up drive measures the offset with cyanrip's `-f`): the offset search's killable slot and the base `offset_search_detail`.
    # **823 -> 829** (2026-12-03, our round 44 lap 4 S10): the ABC's `rip` takes `overwrite_existing` and `lock_tray`, with one sentence of their contract.
    # 938 -> 935 (2026-12-28: the length of the file once every piece was joined)
    # 935 -> 974 (2026-12-29 (TASKS R532, issue #738: a disc scan ends when the drive stops answering, not at 300 s), handed on by run_capture; and R533, a failure's first line that is the ripper's own)
    # 974 -> 1003 (2026-12-29, R532's review: a cancel between two looks, a foreseen refusal, output kept)
    "adapters/rip_backend.py": 1003,  # 2026-12-28 (TASKS R457): +22, the speed check's killable slot and its two optional ABC methods.  # 2026-12-28 (TASKS R507): +8, `run_capture` hands on `on_line`, for a step that must know how far cyanrip has got.  # 2026-12-24 (TASKS R431, the *Disc template* that no rip read is gone): -1.  # 2026-12-23: +35, `ripper_failure_words`, a failed call's first diagnostic with the next steps printed under it, beside `first_diagnostic_line` which it extends (round 47 lap 1 S8).  # 2026-12-19 (TASKS R371): +15, the test script's `cyanrip` verb's own killable slot (`SCRIPT_RIPPER_STEP`), its `ProbeSlot` name and `cancel_script_ripper_step`, beside the other slots and their cancels, where `run_capture` looks a slot up.  # 2026-12-19 (R390): +20, `kill_is_planned`, the caller's word that a timeout kill is the test, recorded as info, and why it is declared and never read off the argv.  # 2026-12-16 (TASKS R49, Stop this track on cyanrip .39's --stop-track-file): +5, the ABC's `stop_track_file` and what it asks of a backend.  # 2026-12-16, TASKS R213: 829 -> 834, `TrackTag.classical`, the work tags passed through like the ISRC. +25 2026-12-03: the declarations probe's killable slot and the two optional ABC methods it and the cache probe's name need (R152, R151)
    # **414 -> 467 on 2026-09-10** (log-verification race, above): the
    # branch that turns an absent footer into `not_determined` when the
    # writer has not been seen to finish. Most of the growth is the comment
    # recording the measurement — verdict stamped at 22:02:08.902, footer
    # written at 22:02:15 — because the branch above it is the 2026-08-20
    # fix for the same field and a reader needs to see the two are different
    # questions, not a duplicate.
    # **467 -> 473** (2026-09-25, the property-test batches): exit 127 from the wrapper is a missing ripper, not an altered log (`binary_missing`, as `flac_verify`).
    "adapters/ripper_log_verify.py": 473,
    # New at 315 (2026-12-28, TASKS R522): still one job, how a tool's run is made,
    # answered and recorded. The answer has a third way to end, the window closing.
    "adapters/tool_run.py": 315,
    # **305 -> 324** (2026-10-21, a derived MP3's ReplayGain is measured on the MP3): the encode drops the FLAC's loudness tags and `transcode_files` hands every written MP3 to `mp3_replaygain.apply`, with whether the set is the whole album; `TranscodeResult.replaygain` records the outcome. The measuring and retagging live in `mp3_replaygain`; only the hand-off is here.
    # **324 -> 333** (2026-11-03, review C4 of the 0.7.117 Full run): `TranscodeResult.encoder_argv`, the argv the first file that encoded ran with, so the MP3 quality that reached ffmpeg is on the record. Where the argv is built and run, so it lives here.
    # **333 -> 337** (2026-11-03, the WAV warning): the WAV docstring and argv comment say what ffmpeg copies into the RIFF INFO chunk, where they said nothing is copied.
    # **337 -> 338** (2026-11-16, TASKS R88): the name of a file we write beside one cyanrip named is now built through `sibling_names`, the one place the before-Start name-length check reads its margin from: one import.
    # **338 -> 527** (2026-12-03, TASKS R201-R203): `derive_disc_image`, `derive_deemphasised` and `derive_excerpt`, with their argv: Critical rule #4 sends every file derived from the master through this one adapter, so the encodes live here; when to make each is `derived_extras.py`'s, the image's cue and proof `disc_image.py`'s.
    # **527 -> 531** (2026-12-04, TASKS R263): `DEFAULT_RUNNER`, the runner the window wraps to count each file the format copy finishes.
    # **531 -> 624** (2026-12-05, TASKS R217: ALAC, AIFF, Opus and Vorbis, each with its argv, the one lossless list `LOSSLESS_FORMATS` and what each format cannot keep (`FORMAT_LOSSES`); Critical rule #4 sends every derived encode through this one adapter)
    # **624 -> 654** (2026-12-05, TASKS R216: `transcode_formats`, several formats in one rip, each from the same masters in turn through this one adapter)
    # **654 -> 727** (2026-12-07, the owner's "Do all" of 2026-12-05, TASKS R217: Opus bitrate and Vorbis quality as arguments with their bounds, `quality_problem` refusing an out-of-range setting at the argv, and Opus and Vorbis copies measured for ReplayGain)
    # **727 -> 816** (2026-12-16, TASKS R318: AAC, its argv, bitrate bounds and loss line, and `extension_clash`, the refusal where files are written of a second format with ALAC's `.m4a`; Critical rule #4 sends every derived encode through this one adapter)
    # **816 -> 822** (2026-12-16, TASKS R352): the MP3's lyrics. ffmpeg 6.1.1 writes the master's LYRICS as a TXXX frame named "USLT"; after the ReplayGain retag `transcode_files` hands each MP3 to `id3_lyrics.give_lyrics_frames`, which makes it the USLT frame players read. Here because this is where every MP3 is made and retagged (the CTDB repair's re-made copies too), and after the retag on purpose: its stream copy would turn a USLT frame back. The frame rewrite itself is `adapters/id3_lyrics.py`.
    # **822 -> 848** (2026-12-28, TASKS R469): one file's encode is a function of its own (`_make_copy`, its answer `_Made`), so several can be made at once; the threads are `adapters/at_once.py`.
    # 848 -> 849 (2026-12-28: a wrapper that finds no ffmpeg is said to be missing, and no file is blamed)
    # 848 -> 852 (2026-12-28, TASKS R522: a close ends the programs that check and copy an album)
    "adapters/transcode.py": 852,
    # **new at 345** (2026-10-21): `adapters/mp3_replaygain.py` does one job, the ReplayGain of a derived MP3: drop the FLAC's figures, measure the MP3 with ebur128, write the figures in cyanrip's format. Over the heuristic by its docstring, which records why each choice was made (cyanrip's formulae, the 0.1 dB resolution, why no R128 tags, why a failure leaves a file untagged).
    # **345 -> 346** (2026-11-16, TASKS R88): the name of a file we write beside one cyanrip named is now built through `sibling_names`, the one place the before-Start name-length check reads its margin from: one import.
    # **346 -> 413** (2026-12-07, the owner's "Do all", TASKS R217: Opus and Vorbis copies measured too, the R128 gains for Opus, and the retag on the Ogg stream)
    # **413 -> 433** (2026-12-28, TASKS R469): the tracks and the album are measured side by side, and the copies tagged so, through `adapters/at_once.py`.
    # 433 -> 434 (2026-12-29 (TASKS R111): blank lines)
    "adapters/mp3_replaygain.py": 434,
    # **1349 -> 1356 on 2026-09-12** (+7): `--rig-session`'s default output
    # directory moved out of `$HOME` and under the one deletable parent, and the
    # growth is the paragraph saying why plus the import of the shared helper.
    # It DELEGATES to `test_session.rig_parent` rather than building the path
    # again -- two call sites each spelling "where our stuff goes" is exactly how
    # $HOME came to hold two different kinds of litter.
    # **1356 -> 1373 (2026-09-22)** (+17): the desktop-entry association. Two
    # lines of code -- `setApplicationName(APP_NAME)` in place of a literal, and
    # the static `QGuiApplication.setDesktopFileName` -- and the rest is the
    # MEASUREMENT, which is the load-bearing part: `setDesktopFileName` is the
    # API that reads like the fix and changes neither half of WM_CLASS on
    # xcb/6.11.2, so a reader who trusts its name deletes the line that is
    # actually holding the pairing up.
    # **1373 -> 1374** (2026-09-24, the sweep that retired the old ripper's name): comments now name the old ripper by its role rather than its name, which reflowed a few lines.
    # **1374 -> 1380 (2026-09-24)**: the startup call that removes INVOCATION_ID
    # before anything spawns, so a container we start is not owned by this
    # window's unit (`container_scope.py`). It has to be here: it must run first.
    # **1380 -> 1379 -> 1391 (2026-09-27)**: -1 when metaflac moved to the composition
    # root (`composition.build_metaflac`), then +12 for `--install-ripper latest` /
    # `latest-beta`. The resolver is its own module (`deps/ripper_latest.py`); what
    # lands here is the call, the refusal's exit, and three help-text lines naming the
    # keywords, beside the `target` resolution they feed.
    # **1391 -> 1555 (2026-09-28)** (+164): on a `--run-script` launch the fatal-error
    # dialog closes itself after `UNATTENDED_FATAL_DIALOG_TIMEOUT_S` (maintainer,
    # 2026-09-27). It lives beside `_show_fatal_dialog` and its re-entrancy guard
    # because the two interact: the guard must hold across the countdown, and the
    # `finally` that clears it is the one that stops the timers and breaks the
    # closure->box reference (measured: one leaked hidden QMessageBox per
    # auto-close without it). A separate module would split one `finally` in two.
    # **1555 -> 1560** (2026-09-30): `app.main` joins `exit_work` after `app.exec()` returns and before `hard_exit` decides how to leave; the exit path is where that join belongs.
    # **1560 -> 1568** (2026-10-05): `app.main` runs the exit check (`exit_work.audit`) after the exit work is joined, so the next session's log says whether a close let go of the drive (operator, 2026-10-05).
    # **1568 -> 1573** (2026-10-19): the fatal-error box takes the active window as its parent, with the comment saying why (operator, 2026-10-19: a prompt never opens as a window of its own).
    # **1573 -> 1482** (2026-10-21, the timed rip): lowered: the `--install-ripper` body moved to `deps/ripper_install.py`, so the `install-ripper` script verb and the flag are two thin callers of one function.
    # **1573 -> 1581** (2026-10-21, TASKS P2 #5): the unattended quit's give-up asks the window to record the cut-short verification in the report before `app.quit()`.
    # **-> 1490** (2026-10-21): the entries above landed together on one branch.
    # **1490 -> 1495** (2026-10-27, external review item 3.4): the default `--rig-session` folder is stamped in UTC, with the reason (ruff DTZ005).
    # **1495 -> 1532** (2026-11-04, TASKS R128 (a)): `_fatal_dialog_parent`, which refuses a hidden `activeWindow()` (activation is asynchronous, so a dialog hidden in one go becomes active after it is hidden, and the box died with it), and the `finally` surviving a box destroyed with its window, with the warning that says so. Both sit beside the box and the `finally` they change.
    # **1532 -> 1545** (same day): `_qt_object_alive`, the liveness check the `finally` asks, in place of `shiboken6.isValid` (not a declared dependency, `tests/test_imports_are_declared.py`).
    # 1590 -> 1596 (2026-12-28, TASKS R508: where the app's logs and their copies are, asked of `log_copies` or said in its one place.)
    # 1596 -> 1598 (a test cut short gets its file to send, TASKS R510)
    "app.py": 1598,  # 2026-12-28 (TASKS R466): +1, the exit check's own module.  # 2026-12-27 (TASKS R462): +16, the crash file started beside the log, the window's sign of life, Qt's messages sent to the log, and the error box naming the problem log.  # 2026-12-26 (TASKS R442): -1, a rig session's folder comes from `paths`.  # 2026-12-24, TASKS R346: 1594 -> 1574, the choice of XWayland moved to `window_system.py`.  # 2026-12-21 (TASKS R404, KDD-53): +37, both excepthooks record the crash as a diagnostic with its traceback (`_record_crash`, never raising), so Copy diagnostics, which the crash dialog names, carries it.  # 2026-12-14 (R306): +3, `--install-ripper list` prints the plain sentence, then Details. 2026-12-09: 1550 -> 1554, R304: the fatal box ends with the next step. R323 (2026-12-09): +6, the app follows who is in front (applicationStateChanged), so no window takes the keyboard from another program
    # **326 -> 349 (2026-09-22)** (+23): `StartupWMClass` in the generated
    # entry, and the comment recording the measured WM_CLASS it has to match
    # (`"__main__.py", "platterpus"`) plus why the value is APP_NAME and not the
    # app-id the file is named for. A guessed string here fails silently -- the
    # pin simply stays dark -- so the derivation is worth more than the line.
    # **349 -> 352** (2026-10-27, external review item 3.4): `gio` is launched by the path `which` found, not its bare name (ruff S607).
    # **352 -> 364** (2026-11-25, the owner's reinstall log): a path the app already moved is followed, and no shortcut is written to a missing file.
    # 364 -> 365 (2026-12-28, TASKS R517 to R520: a move that keeps one whole copy is asked to stop, setup says up to twenty minutes from one place, and a button's height)
    "appimage_integration.py": 365,
    # **753 -> 784 on 2026-09-18**: the paired `integration_declined_version` field and the note recording why the path-only key reproduced the bug it replaced.
    # **784 -> 806 (2026-09-23)**: `APP_STATE_FIELDS`, the one list of fields the app
    # writes for itself, which Settings carries over and the acceptance restore
    # leaves alone. Named here because two surfaces must agree on it.
    # **806 -> 847 (2026-09-24)**: offset-variant re-reads became the default.
    # `DEFAULT_RERIP_OFFSET_VARIANT`, the one default three places read, with the
    # evidence that turned it (a one-frame match passed wrong audio twice), and the
    # v8->v9 step that flips a saved False once. Migrations live here by design.
    # **847 -> 848** (2026-09-24, the sweep that retired the old ripper's name): comments now name the old ripper by its role rather than its name, which reflowed a few lines.
    # **848 -> 849** (2026-09-25, D18: `%N`/`%M` work everywhere): the template comment no longer says multi-disc folders are impossible.
    # **849 -> 851** (2026-09-28, the round-28 Full run): a hand-edited value about to be reset is logged WITH the value (`log_issues(issues, cfg)`), since the reset destroys it.
    # **851 -> 853** (2026-09-28, the `-Z` wording): the `max_retries` and `secure_rerip_matches` comments say `-r` is also the whole-track read ceiling and `-Z N` is N+1 identical reads, not "the CEILING of effort" the 2026-09-21 correction missed here.
    # **853 -> 854** (2026-09-30, the unsafe verbs removed on the maintainer's ruling): `test_script_allow_unsafe` left the dataclass and joined `RETIRED_CONFIG_KEYS` with the reason, so an old config loads without a warning; the entry's comment is one line longer than the field was.
    # **854 -> 851** (2026-10-07, the inert Re-compress FLACs setting removed on the maintainer's ruling): lowered: `recompress_flac_after_rip` left the dataclass and joined `RETIRED_CONFIG_KEYS` with its reason, shorter than the field's own comment was.
    # **851 -> 860** (2026-10-16, TASKS R20 part 2, round 35): the `prefer_disc_isrc` setting and its reason.
    # **860 -> 871** (2026-10-20, the owner's word "yes, read twice by default"): the `second_read_without_accuraterip` setting, with the owner's word that set its default.
    # **871 -> 883** (2026-11-05, TASKS R133, the automatic CTDB repair): `ctdb_repair_after_rip`, the automatic CTDB repair's switch, with its comment.
    # **883 -> 891** (2026-11-17, follow-up to UX review F1: No holds on later launches): `host_setup_declined`, the saved No, with its comment.
    # **891 -> 888** (2026-11-23, TASKS R190): down: the default rips folder moved to `paths.DEFAULT_OUTPUT_DIR`, where the uninstaller reads it without the TOML writer, and the paths import fits on one line.
    # **888 -> 903** (2026-12-03, TASKS R201-R203): `disc_image`, `deemphasised_copy` and `hdcd_check_after_rip`, each with what it does and its default.
    # **903 -> 908** (2026-12-05, TASKS R210): `cover_art_max_px`, the embedded cover's size limit, beside `save_additional_art`.
    # **908 -> 913** (2026-12-05): `rip_on_insert`, off by default, with why (TASKS R214).
    # **903 -> 910** (2026-12-05, TASKS R216: `extra_output_formats`, the formats Settings' Also make adds to a rip, with why it is text)
    # **910 -> 915** (2026-12-05, TASKS R218: `m3u_playlist`, off by default, with why)
    # **915 -> 922** (2026-12-07, TASKS R217: `opus_bitrate_kbps` and `vorbis_quality`)
    # Merged 2026-12-07 on r45-batch (r45-resetup, r45-quickwins and r45-outputs on round 44's close): the real count after the merge, 913 -> 932.
    # **932 -> 935** (2026-12-16, TASKS R318: `aac_bitrate_kbps`)
    "config.py": 959,  # 2026-12-28 (TASKS R457): +1, the note on a drive that ignores a speed.  # 2026-12-28 (TASKS R481): +4, a settings folder we may not look into is handled, not raised.  # 2026-12-24 (TASKS R431, the *Disc template* that no rip read is gone): -11.  # 2026-12-24 (TASKS R430, an unlisted disc is named after the titles you type): +17, the v9→v10 migration, and the setting that did nothing on the retired list.  # 2026-12-16 (merge of R352 into 0.7.138): the real count after the merge, R352's `fetch_lyrics` beside R43's and R318's rows.  # 2026-12-16 (merge of R43 into 0.7.138): the real count after the merge, R43's `ctdb_submit_after_rip` beside R318's `aac_bitrate_kbps`.
    # **1257 -> 1264** (2026-10-06, the lead-in sweep's finding, TASKS *Found while integrating* item 4): the REM, TITLE and
    # PERFORMER values read greedily (`\S(?:.*\S)?`), with the note saying why;
    # one pattern wrapped by the formatter.
    # **1264 -> 1301** (2026-10-26, runs A and D of the 0.7.112 Full runs): `ExpectedCue.disc_isrcs` and `_check_isrcs` expecting the disc's own ISRC under `--prefer-disc-isrc`, with a difference from MusicBrainz a note naming both; the ISRC check's own home.
    # **1301 -> 1313** (2026-11-04, TASKS R122): the parser reads a track's `FLAGS` line into `CueTrack.flags`. Only the reading lives here; the FLAGS PRE rule, which needs the argv and cyanrip's pre-emphasis reading, is `cue_emphasis.py`.
    # 1312 -> 1244 (2026-12-29: code nothing used, removed)
    "cue_validate.py": 1244,
    # **327 -> 426** (2026-09-28, `-Z` that `-r` cannot satisfy): `DEFAULT_MAX_RETRIES`, `retries_flag_value` and `secure_reread_problem`, the convergence rule read from the fork's source. It is a fact about cyanrip's command line that three layers need (the argv chokepoint, the settings validator, the rip worker), which is what this module is for; most of the growth is the mechanism and its citation.
    # **426 -> 429** (2026-09-28, the argv chokepoint half): the mechanism's hardware citation names the committed round-27 log the new test reads, instead of an uncommitted bundle.
    "cyanrip_cli.py": 429,
    # **437 -> 522** (2026-09-28, Check dependencies "seems to freeze, not respond, or give no
    # error"): `probe_deadline` and `_probe_timeout`, which cap every probe a dependency check
    # runs at the check's overall deadline and refuse to START one after it. They live here
    # because the probe is where the waiting happens, and a deadline checked only where the
    # check was scheduled let cyanrip's second version flag start a fresh 60 s wait after the
    # first was killed. Most of the growth is the comment saying why this is a capped timeout
    # and not a timer calling `cancel_version_probes()`: that slot is shared with other callers.
    # **522 -> 527** (2026-09-29): a version probe our cancel ended is logged as stopped,
    # not as a tool that is unavailable (`killable.was_cancelled`).
    # **527 -> 529** (2026-10-06, round 30's closing run: a head-only cut of a tool's output, swept): the failed-probe log line keeps head and tail with the gap counted.
    # **529 -> 552** (2026-10-06): `_capture`, head and tail for every version probe's `raw_output`, the last head-only cut the sweep allowed.
    # **552 -> 554** (2026-12-05, TASKS R217: the ffmpeg probe's docstring names the four new encoders)
    # **554 -> 590** (2026-12-17, TASKS R385): Picard is asked of both Flatpak installations, user then system, the installation named, the version read from the `Version:` line only, and absence logged once with both answers.
    # 590 -> 596 (2026-12-29 (TASKS R522): the one guard on the version question.)
    "deps/checks.py": 596,
    # 1678 -> 1691 (2026-09-06): the round-15 close. `FORK_PIN` rolled to
    # `978f9b0` and the roll is documented where the constant is, because the
    # post-close step is the one this file has already watched go stale.
    # 1691 -> 1705 (2026-09-06, same day): FORK_EXPECTED_VERSION is a LITERAL
    # beside a DERIVED build tag, so the round-15 roll moved one and not the
    # other and the banner named a build that never existed. The growth is the
    # note saying so where the literal is, because the next person to roll a
    # pin reads this file and not the changelog.
    # 1705 -> 1790 at round 16. All comment, no code: the reviewed pin moved and
    # three constants around it now carry the DERIVATION that licenses them —
    # the recomputed source anchor, why the version legitimately did not move
    # with the pin, and why no release sequence was invented for a build the
    # fork has not published. Those are exactly the paragraphs a future reader
    # needs and cannot reconstruct, and splitting the file would separate a
    # constant from the reason it holds. Raised deliberately, which is what
    # this ratchet asks for; the module is still one responsibility.
    #
    # **1783 -> 1835 on 2026-09-07**, for `rig_installs_the_test_pin()` and the
    # two `why` strings it now decides. Round 16 is the first round to name a
    # test pin DISTINCT from the pin under review, and `UNDER_REVIEW_TARGET.why`
    # still read *"what an acceptance run must be on"* — so `--install-ripper
    # list` printed two candidates and called the wrong one mandatory, at 2am, to
    # an operator deciding what to put on the drive.
    #
    # The growth is one derived predicate plus its docstring, and it belongs
    # HERE for the reason the paragraph above gives: it compares `FORK_TEST_PIN`
    # against `PIN_UNDER_REVIEW`, and a comparison of two constants in a
    # different file from the constants is the split this ratchet's own note
    # warns against. Moving it would separate the answer from the two facts it
    # is derived from.
    #
    # **1835 -> 1872 in the same session**, for `_known_pairing_for()`: the SWEEP
    # of the rule the production branch of `target_for_commit` had already
    # learned. That branch knew the approved pin's version and said "not known"
    # for the reviewed and test pins — one of three. The lookup replaces three
    # would-be special cases with one loop over the targets it already holds, so
    # this is the shape that stops the file growing again when a fourth known pin
    # appears.
    # **1872 -> 1890 on 2026-09-08**, for `pin_the_rig_should_install()`.
    # One derived answer to "which build must an acceptance run have installed",
    # extracted at the moment a THIRD caller was about to restate it — two of the
    # three surfaces answering that question had already disagreed inside a week.
    # It compares the two pins, so it belongs beside them for the reason the note
    # above gives.
    # **1890 -> 1900 on 2026-09-12, when round 17 opened** (+10): `PIN_UNDER_REVIEW`
    # moved `a9aedf0` -> `fe4d2c4` and the paired version with it, and both carry the
    # note saying WHY the candidate is deliberately not the bump — their lap 1 §2:
    # `6a9a080` moved the version, `a2523c4` regenerated the artifacts, `fe4d2c4` is
    # the first commit at which they agree, and `6a9a080` is red on its own suite.
    # A bare SHA swap with no record of that distinction is how a release gets cut at
    # the bump, which their §2 says has already cost them one.
    # **1900 -> 1909 the same day** (+9): the round-17 candidate joins
    # `BUILD_TAGS_ACCEPTING_CONSUMER_FLAG`, with the evidence rather than the bare
    # tag. `test_handshake_pin_under_review` requires any capability claimed for the
    # build under review to be listed in the newest FILED provider contract, so the
    # comment cites where `--consumer` and `--verify-log` were read and notes that
    # their lap 1 §3 says the same independently. A bare SHA in a capability set is
    # the unbacked claim that test exists to refuse.
    # **1909 -> 1964 the same day, when round 17 CLOSED and the pin ROLLED** (+55).
    # The roll is the first in three rounds: rounds 15, 16 and 17 all closed GO/GO,
    # and only this one could move `FORK_PIN`, because the fork had never published
    # round 16's `a9aedf0` and a pin cannot roll to a build nobody can install.
    # Four constants moved and each carries its derivation rather than a bare value:
    # `FORK_PIN` -> `fe4d2c4`; `FORK_RELEASE_SEQ_BY_PIN` gains `fe4d2c4: 22`, read
    # out of their `release-manifest.json` rather than their lap;
    # `PIN_UNDER_REVIEW_IS_PUBLISHED` False -> True, with the note that its honest
    # value changed between two commits of ours with nothing in our tree changing;
    # and `FORK_EXPECTED_VERSION` -> `.12`, which the sibling pairing guard caught
    # in the same run as the roll rather than a release later.
    #
    # The growth is comment, and it belongs here for the reason the block above
    # gives: the justification is the load-bearing part of each of these constants,
    # and a roll with no record of why is how a pin moves to a build with nothing
    # behind it.
    # **1964 -> 2006 on 2026-09-15**: `pin_under_review_label()` and
    # `pin_under_review_reason()`, the two short accessors section A needed so it
    # could stop composing its own copy of a sentence this module already owns.
    # Almost all of the growth is the docstrings recording what it printed on the
    # acceptance run — "the build under review (… there is no build under review)"
    # — because the next caller tempted to inline that literal needs the reason,
    # not the rule. They belong beside the pins they read, which is this file.
    # **2006 -> 2029 on 2026-09-16**, for round 21's test pin: `ddc1e8c` ->
    # `3952c03`, plus its retirement row. **Every one of the 23 lines is the
    # REASON, not the values** — the three constants themselves are three lines.
    # What the note has to carry is that this test pin INVERTS the round-16 one
    # directly above it: that one was worth recording because it was byte-identical
    # to the reviewed pin, and this one is worth recording because it is NOT, by
    # 211 insertions across five source files carrying both of round 21's breaking
    # changes. A reader who takes the adjacent reasoning forward gets the opposite
    # of the truth, and this is the one file where "the test pin is the same
    # program" would be believed. The derivation is in the note so nobody has to
    # re-run it, which is the same argument as the accessors' docstrings below.
    # **2029 -> 2060 on 2026-09-17**, for `TEST_PIN_IS_SAME_PROGRAM_AS_REVIEWED`.
    # The constant is one line; the other 30 are why it exists, and they have to
    # be here because this is the file a reader consults when a pin moves. It
    # records that round 16's "accept either pin" widening rested on
    # `git diff a9aedf0..ddc1e8c -- src/` being EMPTY, that round 21 is the first
    # round where that is false, and that the 2026-09-17 session went 247 of 247
    # green on the wrong build because two checks had been widened on the unstated
    # assumption. A bare `False` would be re-derived wrongly the first time
    # somebody assumed test pins are always cosmetic.
    # **2060 -> 2124 on 2026-09-18 (+64)**: round 22 opened on a NEW pin, the
    # first in five rounds to do so, and every added line is the reasoning a pin
    # move has to carry. Three facts a future reader needs where they will look
    # for them: that PIN_UNDER_REVIEW moved while FORK_PIN deliberately did NOT
    # (switching the installed pin mid-round is the one ask the deviation policy
    # still requires); that the release-sequence row is required the moment the
    # pin moves, or the offer tells an operator on a numbered release they are on
    # a hand-installed commit; and that the consumer accept-set entry is the LIVE
    # half of our own round-21 §H2 finding, backed by their published flag table
    # rather than assumed. The queued refactor of this file still stands and a
    # round opening is still not the commit for it.
    # **And the first number written here was 2078, measured before the last of
    # those edits had landed** -- the file's own *is the population I measured
    # closed?* rule, arriving in the commit that raises its ratchet. The gate
    # refused it, which is what a ratchet is for.
    # **2124 -> 2133 (round 22 close, 2026-09-21).** The post-close pin roll:
    # `FORK_PIN` to `2cce60d`, `FORK_EXPECTED_VERSION` to `0.9.4-rc2+platterpus.13`,
    # and `PRODUCTION_TARGET.why` rewritten to describe round 22's evidence rather
    # than round 17's. Every line is prose recording WHY the constant holds what it
    # holds -- which is the same reason this file is oversized and the same reason
    # the queued refactor keeps not happening in a round-close commit: the roll is
    # when the file is being read. Re-measured AFTER the last edit landed, which is
    # the correction the entry above records having got wrong once.
    # **2133 -> 2163 (round 24 open, 2026-09-23).** Two parts, one of them a fix.
    # The round-open move: `PIN_UNDER_REVIEW` to `3e01bb3`, its version pairing,
    # and the `release_seq` 24 row read off their live manifest. And a DEFECT the
    # move surfaced: `rig_installs_the_test_pin()` compared the two pins and never
    # asked which round nominated the test pin, so opening a round with
    # `HANDSHAKE-TEST-PIN: none` pointed the rig at round 21's retired `3952c03`.
    # The fix needs a stated `PIN_UNDER_REVIEW_ROUND` (8 lines with its reason) and
    # a round clause in the predicate (6). Measured after `ruff format`.
    # **Then 2174**, in the same change: two more round-open obligations the gate
    # suite named once the pin had moved — `TEST_PIN_IS_SAME_PROGRAM_AS_REVIEWED`
    # re-derived against `3e01bb3` (now False, with the diff that decided it), and
    # `g3e01bb3` added to the `--consumer` accept-set with the contract row that
    # backs it. Re-measured after the last edit.
    # **2174 -> 2195 (round 24 close on our gate, 2026-09-23).** The roll itself:
    # `FORK_PIN` to `3e01bb3`, `FORK_EXPECTED_VERSION` to `+platterpus.14`, and
    # `PRODUCTION_TARGET.why` rewritten for round 24's evidence. Most of the +21 is
    # the FORK_PIN comment recording that the constant rolled on OUR gate's close,
    # one lap EARLIER than our own lap 2 promised, and why — the two gates close on
    # different laps under v5. Left out, the next reader sees a pin that moved
    # against a sent lap's word with no account of it. Measured after `ruff format`.
    # **2195 -> 2198 (round 25 open, 2026-09-23)**: `PIN_UNDER_REVIEW_ROUND` 24 -> 25,
    # with the three lines saying why a round that reviews TEXT still names the pin.
    # **2198 -> 2226 (round 26 open, 2026-09-23)**: `PIN_UNDER_REVIEW` moves to
    # `df91ae7` (`+platterpus.15`) with the nine lines saying why moving it IS the
    # real-test mechanism and why `FORK_PIN` does not move with it; its release
    # sequence, its build tag in the `--consumer` accept-set with the contract that
    # licenses it, the re-derived same-program flag, and the round-26 pairing line.
    # **2226 -> 2239 (2026-09-23)**: the menu stops offering a test pin the open
    # round did not nominate, with why it is the same predicate the rig uses.
    # **2239 -> 2328 (2026-09-24)**: `accepted_rig_builds`, `expected_rig_build_text`,
    # `current_test_pin` and `retired_test_pins` — the one place that answers "which
    # builds may the rig be on?", beside the predicate they derive from. Section A,
    # the evidence manifest, the dependency report and the ripper check each derived
    # it themselves from the raw test-pin constant, and on 2026-09-24 section A
    # refused the build round 26 reviews (docs/testing.md §5.bq). Four copies became
    # one function here, so this file grew and those shrank.
    # **2328 -> 2340 (2026-09-24, round 26 close)**: the roll of `FORK_PIN` and
    # `FORK_EXPECTED_VERSION` to `df91ae7`, each with the history the constant's own
    # comment keeps, as every roll since round 7 has.
    # **2340 -> 2362 (2026-09-24, round 27 open)**: `PIN_UNDER_REVIEW` moves to
    # `221a1df` (`+platterpus.16`) with why, its release sequence, its build tag in
    # the `--consumer` accept-set with the contract that licenses it, the re-derived
    # same-program flag, and the round-27 pairing line.
    # **2362 -> 2382 (2026-09-25)**: `is_the_build_under_review`, the one predicate
    # the update offer and the setup wizard now both ask, so neither can replace the
    # build a round is reviewing (0.6.59 did, before the first Full run).
    # **2382 -> 2397 (2026-09-26, round 27 closed on our gate)**: `FORK_PIN` rolls to
    # `221a1df` and `FORK_EXPECTED_VERSION` to `.16`, each with the dated record of
    # where it was read and cross-checked, as every roll before it.
    # **2397 -> 2417 (2026-09-26)**: the two targets' menu lines became functions
    # (`test_target_why`, `under_review_target_why`) so a test can supply a round
    # state and reach them (`docs/testing.md` §5.bq); production text is unchanged.
    # **2417 -> 2441 (2026-09-26, round 28 open)**: `PIN_UNDER_REVIEW` moves to
    # `e0471f4` (`+platterpus.17`) with why, its release sequence, its build tag in
    # the `--consumer` accept-set with the contract that licenses it, the re-derived
    # same-program flag, and the round-28 pairing line.
    # **2441 -> 2452 (2026-09-28, round 28 closed on our gate)**: `FORK_PIN` rolls to
    # `e0471f4` and `FORK_EXPECTED_VERSION` to `.17`, each with the dated record of
    # where it was read and cross-checked, as every roll before it.
    # **2452 -> 2477 (2026-09-28, round 29 open)**: `PIN_UNDER_REVIEW` moves to
    # `51cc789` (`+platterpus.18`) with why, its release sequence, its build tag in
    # the `--consumer` accept-set with the contract that licenses it, the re-derived
    # same-program flag, and the round-29 pairing line.
    # **2477 -> 2492 (2026-09-29, round 29 closed on our gate)**: `FORK_PIN` rolls to
    # `51cc789` and `FORK_EXPECTED_VERSION` to `.18`, each with the dated record of
    # where it was read and cross-checked, as every roll before it; the production
    # target's `why` names round 29's run.
    # **2492 -> 2527 (2026-09-30, `.19` under review before round 30 has a lap)**:
    # `PIN_UNDER_REVIEW` moves to `174a134` with why, and why it was read from the
    # fork's published manifest rather than a lap; its release sequence, its build tag
    # in the `--consumer` accept-set with the contract that licenses it, the
    # re-derived same-program flag, and the pairing line.
    # **2527 -> 2566** (2026-10-06): `.20` (`5704062`) becomes the build under
    # review, read off the fork's manifest with its beta channel split from stable:
    # its release sequence, its build tag in the `--consumer` accept-set with the
    # contract that licenses it, `.19` kept in the `-Y` set because it is still the
    # fork's stable channel, the re-derived same-program flag and the pairing line.
    # The derivations are the record of what licenses each value, so they stay
    # beside the constants they license.
    # **2566 -> 2596 (2026-10-07, round 30 closed on our gate)**: `FORK_PIN` rolls to
    # `174a134`, the round's declared pin, and the comment records why it is not
    # `5704062` (R4; `.20`'s logs say NOT a released build); the pin under review
    # returns to the same commit, and the meson-options and same-program
    # derivations are re-run against it. Each derivation stays beside its constant.
    # **2596 -> 2635 (same day)**: `.21` (`ca3f3ea`) becomes the pin under review for
    # round 31, read off the fork's manifest at `edf6b2c`, with its release
    # sequence, flag-set entries and the re-run same-program derivation.
    # **2635 -> 2643 (2026-10-07, the 0.6.66 Full run)**: the build-under-review
    # clause names its round instead of calling it open, and says so in its docstring.
    # 2643 -> 2660 (2026-10-11): round 31's close, recorded beside FORK_PIN,
    # FORK_EXPECTED_VERSION and PIN_UNDER_REVIEW as every roll before it was.
    # 2660 -> 2697 (2026-10-12): round 32 opens on `.22` (`200530e`): its release
    # sequence, the pin under review's history line, the pairing, and the consumer
    # and verify-log entries (`.21` named in the second, ahead of FORK_PIN's roll).
    # 2697 -> 2714 (2026-10-14): round 32's close, recorded beside FORK_PIN,
    # FORK_EXPECTED_VERSION and PIN_UNDER_REVIEW as every roll before it was; the
    # production menu sentence, rewritten for round 32, is one line shorter.
    # 2714 -> 2716 (2026-10-14): round 33 opens, reviewing `.22` again; the pin under
    # review's round moves to 33 with its history line, as every round before it.
    # 2716 -> 2741 (2026-10-15): `.23` (`891c79e`) becomes the build under review
    # for round 34: its release sequence, the pin under review's history line, the
    # pairing, its consumer-flag entry, and `.22` named in the verify-log set ahead
    # of FORK_PIN's roll.
    # 2741 -> 2751 (2026-10-16): round 34's close rolls FORK_PIN and
    # FORK_EXPECTED_VERSION to `.23`, each roll recorded beside its constant.
    # **2751 -> 2773** (2026-10-16, round 35 opens): `.24` becomes the build under review (`PIN_UNDER_REVIEW` `93afa15`, its release sequence 35, its consumer-flag row, its version), each with the source it was read from, as every round open adds.
    # **2773 -> 2796** (2026-10-16, TASKS R20 part 2, round 35): `BUILD_TAGS_ACCEPTING_PREFER_DISC_ISRC` and its reader, beside the other per-build capability sets.
    # **2796 -> 2820** (2026-10-19, round 35 moves to `.25` on the operator's override of R4, the fork's lap 15): `PIN_UNDER_REVIEW` `5f1d036`, its release sequence 36, its consumer-flag and `--prefer-disc-isrc` rows, its version, each with the source it was read from.
    # **2820 -> 2826** (2026-10-19): `.24` (`93afa15`) named in `BUILD_TAGS_ACCEPTING_VERIFY_LOG` by commit, with its reason, now that `.25` is under review and `.24` is no longer covered by being the pin under review.
    # **2826 -> 2840** (2026-10-20): the roll to `5f1d036` on round 35's close, recorded beside `FORK_PIN`, `FORK_EXPECTED_VERSION` and the production target's reason, as each roll is.
    # **2840 -> 2844** (2026-10-20): `.23` listed by name in the `--verify-log` set, which the roll off `891c79e` would otherwise drop while it is still the fork's stable channel.
    # **2844 -> 2846** (2026-10-21): `PIN_UNDER_REVIEW_ROUND` 36, its history line beside it, as each round's is.
    # **2846 -> 2887** (2026-10-21, round 36's pin moves to `.26` on the owner's word, the fork's lap 4): `PIN_UNDER_REVIEW` `ca0f097`, its release sequence 37, its consumer-flag and `--prefer-disc-isrc` rows, its version, `.25` named in the `--verify-log` set, each with the source it was read from.
    # **2887 -> 2918** (2026-10-26, round 36 lap 7 S3): `BUILD_TAGS_ACCEPTING_PREFER_ACCURATERIP_MATCH`, empty until `.27` is released, and its reader, beside the other per-build capability sets.
    # **2918 -> 2957** (2026-10-26, round 36's pin moves to `.27` on the owner's word, the fork's lap 10): `PIN_UNDER_REVIEW` `5aeefc4`, its release sequence 38, its consumer-flag, `--prefer-disc-isrc` and `--prefer-accuraterip-match` rows, its version, `.26` named in the `--verify-log` set, each with the source it was read from.
    # **2957 -> 3081** (2026-10-26, the claude-code-skills review, item 2.1): the full commit beside each named pin (`FORK_PIN_FULL`, `PIN_UNDER_REVIEW_FULL`, `FORK_TEST_PIN_FULL`, `full_commit_for`, `ForkTarget.full_commit`) and the build script's refusals of a wrong HEAD, a dirty tree and a `-dirty` banner. Kept here rather than split out: the build script and the pins it checks are the one fact this module owns, and the build script is a string the step engine passes whole, so moving half of it would put the HEAD check and the checkout it checks in two files.
    # **3081 -> 3113** (2026-10-26, the claude-code-skills review of 2026-10-26, item 2.2): `is_dirty_build`, the one predicate for a `-dirty` build, beside `release_seq_for_commit`, which still orders one at its release, and `is_the_build_under_review` refusing one.
    # **3113 -> 3124** (2026-10-28): the roll to `5aeefc4` on round 36's close, recorded beside `FORK_PIN` and `FORK_EXPECTED_VERSION`, as each roll is.
    # **3124 -> 3126** (2026-10-29): `PIN_UNDER_REVIEW_ROUND` 37, with round 37's opening recorded beside it.
    # **3126 -> 3159** (2026-11-03, round 37's pin moves to `.28` at its release, the fork's lap 4): `PIN_UNDER_REVIEW` `3f288fb`, its release sequence 39, its consumer-flag, `--prefer-disc-isrc` and `--prefer-accuraterip-match` rows, its version, each with the source it was read from.
    # **3159 -> 3178** (2026-11-03): the roll to `3f288fb` on round 37's close, recorded beside `FORK_PIN` and `FORK_EXPECTED_VERSION`, as each roll is, and `.27` named in the `--verify-log` set, which it reached only as `FORK_PIN`.
    # **3178 -> 3180** (2026-11-04): `PIN_UNDER_REVIEW_ROUND` moves to 38 when the fork's lap 1 opens round 38, recorded beside the constant as each round is.
    # **3180 -> 3218** (2026-11-04, round 38's pin moves to `.29` at its release, the fork's lap 5): `PIN_UNDER_REVIEW` `8d2ca72`, its release sequence 40, its consumer-flag, `--prefer-disc-isrc` and `--prefer-accuraterip-match` rows, its version and full commit, each with the source it was read from.
    # **3218 -> 3232** (2026-11-04): the build script pins `core.abbrev 7` so the fork's build tag cannot grow with the clone (the owner's refused `.29` install), and its refusal names a longer short hash.
    # **3232 -> 3280** (2026-11-05, round 38's pin moves to `.30` at its release, the fork's lap 12): `PIN_UNDER_REVIEW` `5cc1c6b`, its release sequence 41, its consumer-flag, `--prefer-disc-isrc` and `--prefer-accuraterip-match` rows, its version and full commit, each with the source it was read from; and `.29` named in the `--verify-log` set, which it reached only as `PIN_UNDER_REVIEW`.
    # **3280 -> 3316** (2026-11-11, round 39): `BUILD_TAGS_ACCEPTING_REREAD_TIME_LIMIT` and its accessor, each build cited by its own contract's P1 line, beside the other gated options' sets.
    # **3316 -> 3339** (2026-11-11): round 38's close, recorded beside FORK_PIN, FORK_EXPECTED_VERSION and the --verify-log set as every roll's was.
    # **3339 -> 3419** (2026-11-11, round 39 names `.31`, the fork's lap 1): `PIN_UNDER_REVIEW` `e531a33` and its round, its release sequence 42, its full commit and version, its consumer-flag, `--prefer-disc-isrc`, `--prefer-accuraterip-match` and `--reread-time-limit` rows, `.30` named in the `--verify-log` set, and `BUILD_TAGS_ACCEPTING_REREAD_UNTIL_ACCURATERIP` with its accessor beside the other gated options' sets, each with the source it was read from.
    # **3419 -> 3434** (2026-11-13): round 39 closes; FORK_PIN rolls to e531a33 with its record.
    # **3434 -> 3484** (2026-11-13, round 40 names `.32`, the fork's lap 1): `PIN_UNDER_REVIEW` `edb73dd` and its round, its release sequence 43, its full commit and version, its consumer-flag, `--prefer-disc-isrc`, `--prefer-accuraterip-match`, `--reread-time-limit` and `--reread-until-accuraterip` rows, and `.31` named in the `--verify-log` set, each with the source it was read from.
    # **3484 -> 3494** (2026-11-16): round 40 closes; FORK_PIN rolls to edb73dd with its record.
    # **3494 -> 3575** (2026-11-16, TASKS R24): `BUILD_TAGS_BOUNDING_OVERREAD`, `FIRST_RELEASE_BOUNDING_OVERREAD` and the tri-state `bounds_overread`, beside the other per-build sets, each of the nine builds cited at its own source (`cyanrip@<sha>:src/cyanrip_main.c` and `cyanrip_log.c`), so `overreadprobe.txt` asks one fact instead of typing `.24`'s tag.
    # **3575 -> 3633** (2026-11-16, round 41 names `.33`, the fork's lap 1): `PIN_UNDER_REVIEW` `13bec0a` and its round, its release sequence 45 (and `edb73dd`'s second number, 44, on stable), its full commit and version, its consumer-flag, `--prefer-disc-isrc`, `--prefer-accuraterip-match`, `--reread-time-limit`, `--reread-until-accuraterip` and bounded-overread rows, and `.32` named in the `--verify-log` set, each with the source it was read from.
    # **3633 -> 3691** (2026-11-16, round 41 moves to `.34`, the fork's lap 3 S9 on the owner's word): `PIN_UNDER_REVIEW` `fb28088` and its record, its release sequence 46 (the row that makes `.34`'s exit 74 read by its class), its full commit and version, its consumer-flag, `--prefer-disc-isrc`, `--prefer-accuraterip-match`, `--reread-time-limit`, `--reread-until-accuraterip` and bounded-overread rows, and `.33` named in the `--verify-log` set, each with the source it was read from.
    # **3691 -> 3763** (2026-11-17, the fork's round 41 lap 5 S18): `AR_GUIDED_CONVERGENCE_BUILDS` and `OTHER_READS_COMPLETE_BUILDS` moved here from `track_record_sources.py` (which re-exports them and shrank), beside the other per-build sets, so naming a build names it in them too; `.32` to `.34` added, each cited at its own source (`cyanrip@<sha>:src/cyanrip_main.c` and `cyanrip_log.c`).
    # **3763 -> 3778** (2026-11-18): round 41 closes; FORK_PIN rolls to fb28088 with its record.
    # **3778 -> 3861** (2026-11-23, round 42 names `.35`, the fork's lap 1): `PIN_UNDER_REVIEW` `1280aa4` and its round, its release sequence 47 (and its second number, 49, after `.34` went to stable), its full commit and version, its consumer-flag, `--prefer-disc-isrc` (now a no-op in `.35`), `--prefer-accuraterip-match`, `--reread-time-limit`, `--reread-until-accuraterip`, bounded-overread, AccurateRip-guided and complete-other-reads rows, and `.34` named in the `--verify-log` set, each with the source it was read from.
    # **3861 -> 3872** (2026-11-25): round 42 closes; FORK_PIN rolls to 1280aa4 with its record.
    # **3872 -> 3908** (2026-11-25, TASKS R249, PLANNING KDD-49: the owner's Full run showed one commit built two ways): `FORK_PIN_MESON_OPTIONS` and `PIN_UNDER_REVIEW_MESON_OPTIONS` with their reasons, passed by both targets and by `target_for_commit` on either pin.
    # **3908 -> 3938** (2026-11-30, round 44 groundwork): `.36` (`ed95bf2`) named the build under review: its release row, its tag in six per-build sets each with the P1 line its contract carries it on, and the two build-number sets with the source lines read at `ed95bf2`; the same record every build under review has carried.
    # **3938 -> 3986** (2026-12-03, round 44's closing pin): `.37` (`a815ed3`) named the build under review: its release row, its tag in six per-build sets each with the P1 line its contract carries it on, and the two build-number sets with the source lines read at `a815ed3`; and `.36` (`ed95bf2`) named in the `--verify-log` set, since it leaves `PIN_UNDER_REVIEW` while rigs on the beta run it.
    # **3986 -> 4060** (2026-12-03, our round 44 lap 4 S10): `BUILD_TAGS_ACCEPTING_OVERWRITE_EXISTING` (`.36`, `.37`), `_LOCK_TRAY` and `_READ_C2` (`.37`), each with the P1 line and `GEN_OPT_ONE` it was read from, and their three accessors beside the other gated options' sets.
    # **4060 -> 4077** (2026-12-04, TASKS R261, a screen audit): the build picker named its rows by the program's `kind` keys and showed a lap path and a rule number; `_CHOICE_NAMES` gives each row the glossary's name, and `ForkTarget.record` keeps the approval's lap path for its test, off the menu. Both belong to the class whose label and target they describe.
    # **4060 -> 4061** (2026-12-04, TASKS R262): `ripper_choices` names Change cyanrip build…, which lists the published builds too.
    # **-> 4078** (2026-12-04, r45-buttons merged with the session branch): R262's changes and R261/R264's together.
    # **4078 -> 4099** (2026-12-07, round 44's close): `FORK_PIN` rolls to `.37` (`a815ed3`), recorded beside the constant with the closing laps and the evidence, as every roll's is; the approved build's menu line names round 44; and `.35` (`1280aa4`) named in the `-Y` set, which held it only as `FORK_EXPECTED_BUILD_TAG`.
    # R45 (2026-12-08): round 45 opens; PIN_UNDER_REVIEW_ROUND's history gains its line, 4099 -> 4102.
    # **4102 -> 4168** (2026-12-09, round 45's build under test): `.38` (`6366c07`, unpublished) named the build under review: the move beside the constant, `PIN_UNDER_REVIEW_IS_PUBLISHED` False with why, its tag in eight per-build sets each with the P1 line its contract carries it on, and the two build-number sets with the source lines read at `6366c078`.
    # 4585 -> 4623 (.42's lists and its contract, 2026-12-29)
    # 4623 -> 4645 (.42 named the build under test, 2026-12-29)
    "deps/fork_source.py": 4645,  # 2026-12-28 (round 48 close): +18, the roll to `.41` and `.40` kept in the -Y set.  # 2026-12-27 (TASKS R458): +12, `.41` published: its release row, the published flag True, and where each was read.  # 2026-12-27 (TASKS R452, the fork's `.41`): +70, `178ed48` named the build under review: the pin's move, its round, why it is not published, its version, and its row in each per-build set with the contract or source line that puts it there.  # 2026-12-26 (round 47 close): +20, the roll to `.40`, its release 59 and `.39` kept in the -Y set.  # 2026-12-24 (R423): +14, `.40`'s release row, the published flag True and why, and the regenerated contract's name.  # 2026-12-23 (the fork's round 47 lap 1): +52, `.40` (`9559c6f`) named the build under review and in every per-build set, each with where its contract lists it.  # 2026-12-23: +3, `.39` is also release 57, on stable since the close.  # 2026-12-23 (round 46 close): +17, the roll to `.39` and `.38` kept in the -Y set. 2026-12-19 (R389): +17, `.39`'s release row, the published flag True and why, and the three notes that it is published.  # 2026-12-16 (TASKS R49, Stop this track on cyanrip .39's --stop-track-file): +18, `BUILD_TAGS_ACCEPTING_STOP_TRACK_FILE` with its P1 line and source, and its accessor, beside --stop-disc-at-exit's.  # 2026-12-16 (R372, the fork's round 46 lap 3): +77, `.39` rebuilt at `b01dfff` named the build under review: the pin's move, its round, unpublished state, meson options and version with their reasons, and its row in each per-build set with the P1 line or source line that puts it there. 2026-12-16: +1, why PIN_UNDER_REVIEW_ROUND is 46 (the fork's round 46 lap 1).  # 2026-12-14 (merge of 0.7.137's tidy-ups): the real count after the merge. 2026-12-14 (R241): +5, `UPSTREAM_REPO_URL`, which the bill of materials read out of the retired colon kit's setup script, and why it lives beside the fork's URL. 2026-12-14 (merge of 0.7.137's harness and menus work): both, the real count after the merge. 2026-12-14 (R306): +29, one plain first sentence per kind of build (`plain_build_sentence`). 2026-12-14 (merge of round 45's close and 0.7.137's harness): both. 2026-12-14 (round 45 close): +21, the roll to `.38` and `.37` kept in the -Y set. 2026-12-13 (R343): +10, `.38`'s release row and why the published flag is now True. 2026-12-14 (the fork's T3, round 45): +16, `.38`'s `--stop-disc-at-exit` gate set and its accessor, beside the other gate sets they mirror. 2026-12-14 (R342): +17, `.38`'s `--measure-accurate-stream` gate set and its accessor, beside the other gated flags. 2026-12-13 (R343): +10, `.38`'s release row and why the published flag is now True.
    # One job, stated as a question: *which link in the ripper chain fails to
    # exit?* The four parts — spawn one invocation under a deadline, orchestrate
    # the four invocations, decide the narrowest verdict they support, render the
    # record — are the steps of that single answer, and splitting the decision
    # table away from the observations it reads would put a claim and its
    # evidence in different files. Roughly 40% of the lines are the comments
    # explaining why each bound and each tri-state is there, which the cohesion
    # heuristic is explicitly not meant to punish.
    # **510 -> 511** (2026-10-27, external review item 3.3): `encoding="utf-8"` on each text-mode subprocess pipe, so the child's bytes are decoded as UTF-8 under any locale; one keyword per call, swept by `tests/test_inbound_text.py`.
    "deps/ripper_wrapper_probe.py": 511,
    # **663 -> 688 (2026-09-25)**: the default wizard keeps the build under review, records that it did, and says so in its 'already present' line.
    # **688 -> 695** (2026-10-26, the claude-code-skills review of 2026-10-26, item 2.2): a `-dirty` build of the target is not the target installed, so the wizard builds the clean one over it.
    # **695 -> 705** (2026-11-23, TASKS R190): the install note. A Distrobox or podman install that succeeds is recorded (`system_packages_marker`), so the uninstaller offers to remove what we installed and nothing else; the field and the call sit beside the step that installs.
    # **705 -> 742** (2026-12-21, TASKS R404, KDD-53): a failed step records its command whole, argv, exit code, output head and tail and the host's os-release IDs (`FailedCommand`, `_host_line`), through `diagnostics.record_command_failure`, beside the step that ran it.
    # 742 -> 748 (2026-12-29 (TASKS R522): the one guard on the version question.)
    "deps/host_setup.py": 748,
    # **343 -> 392 (2026-09-21).** The menu-cache rebuild the uninstaller never
    # did, and the comment saying why it is unconditional on the failure path and
    # absent on a dry run. Installing refreshed the caches and uninstalling did
    # not, so the launcher kept an entry pointing at a deleted AppImage — a
    # real-user screenshot. Most of the growth is that explanation, which is the
    # part that stops somebody "simplifying" it back to a step or to always-on.
    # **392 -> 393** (2026-09-24, the sweep that retired the old ripper's name): comments now name the old ripper by its role rather than its name, which reflowed a few lines.
    # **393 -> 407** (2026-11-23, TASKS R190, "include everything in the
    # uninstaller"): rewritten as scan -> plan -> remove -> re-scan over the one
    # footprint list. The list itself moved out (`install_footprint.py`), as did
    # the plan (`uninstall_plan.py`), Picard's Flatpak items
    # (`flatpak_footprint.py`) and the killable runner (`uninstall_runner.py`).
    # What stays is every probe and removal that runs a container tool, kept in
    # this one file on purpose: it is the only uninstall module on the
    # container-tool allowlist below, and splitting it would add a second.
    # **407 -> 420** (2026-12-26, TASKS R445): each item is checked against the music
    # folder just before it goes, and one that holds it is kept and said.
    "deps/host_teardown.py": 444,  # 2026-12-28 (TASKS R482, R485): +19, `open_copies`, and the logs taken up again when a folder stays.  # 2026-12-27 (TASKS R462): +5, the logs are let go of before their folder is removed.
    # **new at 367** (2026-11-23, TASKS R190): born over 300. **One list, kept as
    # one module deliberately**: the point of it is that every place Platterpus
    # writes is named in a single readable sequence, in removal order, which both
    # uninstallers read. It is data with a comment per entry; splitting it would
    # bring back the two lists that drifted. Where the folders are is already
    # split out (`user_locations.py`).
    # **367 -> 370** (2026-12-26, TASKS R442, R445): the rips group is gone, and the one
    # output folder and the old log folder are two entries.
    "deps/install_footprint.py": 377,  # 2026-12-27 (TASKS R462): +7, the problem log's folder.
    # **new at 458** (2026-12-26, TASKS R446): born over 300. **One list, kept as one
    # module deliberately**, like the footprint above: every name the clean-up may
    # offer, the checks that keep the music out of it, and the clearing that repeats
    # those checks. Apart, the clearing could trust a list the checks had not seen.
    # 463 -> 582 (the clean-up covers what the app does not need and says what it leaves out, TASKS R509)
    "old_files.py": 582,  # 2026-12-26 (R446): +5, the fork's older folder it asked us to list (its round 47 lap 5 S15).
    # **new at 348** (2026-12-26, TASKS R446): born over 300. One dialog, one flow: the
    # list with its boxes, the age, and what the button did. What is listed and why
    # is `old_files.py`; the thread is `workers/old_files_worker.py`.
    # 349 -> 382 (the clean-up covers what the app does not need and says what it leaves out, TASKS R509)
    # 382 -> 389 (the clean-up covers what the app does not need and says what it leaves out, TASKS R509)
    "ui/clean_up_dialog.py": 388,  # 2026-12-27 (TASKS R454): +1, that a crash's temporary files are deleted.
    # **new at 376** (2026-11-23, TASKS R190): crossed 300 when the dialog gained
    # its keep boxes, the rips and system-package boxes, the preview from a
    # worker scan and the re-scan's result. One dialog, one flow; the wording it
    # shares with the command line (`uninstall_plan.preview_lines`, `summary`)
    # already lives outside it.
    # **376 -> 379** (2026-12-05, TASKS R307): its committing button takes the shared 44 px height, with why.
    # **379 -> 363** (2026-12-26, TASKS R445): the box that deleted the rips is gone.
    "ui/uninstall_dialog.py": 368,  # 2026-12-28 (TASKS R482): +5, it stops while another copy is open.
    # **new at 348** (2026-12-21, TASKS R400): crossed 300 when a new disc scan
    # began closing the unknown-album offer an older scan left open
    # (`_close_superseded_unknown_offer`), beside the release picker's
    # `_close_superseded_picker`, and the offer learned to say it was superseded
    # rather than declined. Cohesive: when the picker and the no-match offer
    # open and close; one helper's sibling belongs in the file with it.
    # **348 -> 389** (2026-12-25, TASKS R432): the picker's answer is taken as it
    # closes, not when `exec()` returns, which a window opened after it can hold
    # up. The same job, said once: when the picker opens, closes and is answered.
    # 389 -> 395 (R532: what else goes on during the second look)
    "ui/main_window_picker.py": 395,
    # **new at 371** (2026-12-05, TASKS R211): crossed 300 when the unknown-album
    # window gained Submit this disc ID to MusicBrainz, its sentence saying what it
    # does, and the click handler that opens the page. Still the one flow a disc
    # MusicBrainz does not know goes through: the window that offers the rip, and
    # the helpers that tag it afterwards; the address check is in `parsers/cd_info.py`.
    # 409 -> 410 (2026-12-29, R532's review: the tick box says typing is kept)
    "ui/unknown_album.py": 410,  # 2026-12-24 (TASKS R430, an unlisted disc is named after the titles you type): +13, the offer says that typed titles name the files, and each file's track number is handed in from the rip's log.  # 2026-12-21: 390 -> 395, R400: the offer carries the scan that asked it and whether a newer scan closed it unanswered, as the release picker does.  # 2026-12-16: 367 -> 390, R209: the offer carries CTDB's albums (`CtdbAlbumOffer`, its own module), and `ctdb_section`/`ctdb_choice`. 2026-12-14: 371 -> 367, R351: its tags come from tag_preview.unknown_album_tags, which the tag view reads too.
    # **new at 343** (2026-09-28, the same report): `CHECK_DEADLINE_S`, the report's
    # `unchecked` / `unchecked_reason` fields, the deadline in `check_all`, and
    # `describe_unchecked` — the ONE wording of an incomplete check that five surfaces read.
    # It crossed 300 because a stopped check used to return a partial report with no marker;
    # marking it belongs with the report it marks (Critical rule #6), not in the UI.
    # `_record_ok` was split out of `check_all` so the loop stays readable at its new length.
    # 355 -> 371 (a wait for the first report, TASKS R510)
    "deps/manager.py": 371,  # +12 2026-12-05: the report carries the ripping container's identity, read after the probes (R310)
    # **608 -> 613** (2026-10-06, round 30's closing run: a head-only cut of a tool's output, swept): three refusals quote the manifest value head and tail, counted, and the import.
    "deps/ripper_manifest.py": 630,  # 2026-12-19 (R389): +17, `RipperManifest.row_for_commit`, the one lookup of a build in the fork's own manifest, which the update offer and the de-emphasis grade share.
    # **777 -> 782 (2026-09-24)**: asks `current_test_pin()` / `retired_test_pins()`
    # instead of the raw constant, and says why in four lines (§5.bq).
    # **782 -> 800 (2026-09-25)**: the up-to-date offer keeps the build under review instead of offering the approved pin over it.
    # **800 -> 810 (2026-09-28)**: the offer names each build by version, commit and
    # fork release through `ripper_standing`, and names the round testing it.
    # **810 -> 868** (2026-10-06): `_build_under_review_note`, so an up-to-date answer on one channel names the build an open round reviews on the other, and the in-app route to it.
    # **868 -> 929** (2026-10-26, the claude-code-skills review of 2026-10-26, item 2.2): `_dirty_build_offer`, decided before any prefix comparison, so a `-dirty` build is offered the clean build instead of being told it is current; it belongs beside the other offers it pre-empts.
    # **929 -> 937** (2026-11-16, round 41): a manifest row for the commit already installed is current, whatever its number (`edb73dd` republished as release 44 on stable while our map says 43), so a rig is never offered its own build again; beside the `newer_than` call it corrects.
    # **937 -> 977** (2026-11-17, UX review of 0.7.127 F1/F2/F4: answering No to the first-run setup question means no): `install_question`, the offer's one plain question with the record kept for Show Details, and the expected-build sentence says which app version the approving round tested with.
    # **977 -> 982** (2026-12-04, TASKS R262): `RipperOffer.published`, the rows Change cyanrip build… lists.
    # 983 -> 988 (2026-12-28, TASKS R517 to R520: a move that keeps one whole copy is asked to stop, setup says up to twenty minutes from one place, and a button's height)
    "deps/ripper_offer.py": 988,  # 2026-12-19 (R389): -5, `_seq_from_manifest` asks `RipperManifest.row_for_commit`.  # 2026-12-14 (R281): +6, six messages say not yet approved with the report's value in brackets, each now one line longer.
    # +4 on 2026-09-04: one KNOWN_CODES entry (`ripper.secure_rerip_verdict`)
    # and the three comment lines saying why it is not a fatal. The registry is
    # this module's point — a code declared anywhere else would defeat it.
    # **685 -> 691** (2026-09-25, the property-test batches): `bounded_output` clamps its bounds and always keeps the tail.
    # **691 -> 693** (2026-09-28, the round-28 Full run): the `ripper.secure_rerip_verdict` entry says it is graded by direction and names its track.
    # **693 -> 695** (2026-09-29): `deps.command_cancelled`, a probe Platterpus stopped itself.
    # **695 -> 717** (2026-10-06, round 30's closing run: a head-only cut of a tool's output, swept): `bounded_chars`, the one-line form of `bounded_output`, so the fourteen head-only cuts fixed with the sweep share one helper instead of fourteen slices.
    # **717 -> 716** (2026-10-07, the inert Re-compress FLACs setting removed on the maintainer's ruling): lowered: the `flac.recompress_failed` code.
    # **716 -> 725** (2026-11-05, TASKS R133, the automatic CTDB repair): the repair's codes in `KNOWN_CODES`, two of them in use since 2026-11-04 and unlisted.
    # **725 -> 728** (2026-12-03, our round 44 lap 4 S9: `.37`'s reworded lines read in both forms): `ripper.warning` in `KNOWN_CODES`, the code `.37`'s warnings are recorded under; the warnings themselves are classed in `ripper_line_wordings.py`.
    # **748 -> 750** (2026-12-28, TASKS R468): one code in `KNOWN_CODES`, `ctdb_repair.not_made_after_all`, and its line of comment.
    # 750 -> 751 (2026-12-29, R532's review: a cancel between two looks, a foreseen refusal, output kept)
    "diagnostics.py": 751,  # 2026-12-27 (TASKS R462): +5, how an earlier run ended.  # 2026-12-24 (TASKS R346): +3, `app.xwayland_unavailable`.  # 2026-12-21 (TASKS R403): +10, a diagnostic's detail is kept as a head and a tail with the gap counted, and `exception()` puts the traceback before the caller's detail, so a long detail cannot cut either the FATAL line or the traceback.  # 2026-12-19 (R390): +2, `deps.command_killed_as_planned` in `KNOWN_CODES`.
    # **411 -> 423 on 2026-09-10** (log-verification race, above):
    # `FORCE_STOP_COUNTDOWN_S` moved here from the UI module that arms the
    # timer, because the rip worker's log wait must outlast it. Two
    # expressions of one number is exactly how the wait and the countdown
    # could stop agreeing; this file is the one whose docstring already
    # explains why the countdown exists at all.
    # **423 -> 411** (2026-09-24, the sweep that retired the old ripper's name): down: the old ripper's config reader, kill pattern or reference line was removed.
    # 405 -> 417 on 2026-09-28 (review R6): `_host_tool`, so pkill/fuser/eject skip the container exports on PATH as well as in their own lists; rule #3's exception says the host goes first, and this module is where that exception lives.
    # **417 -> 525** (2026-09-30): the shutdown path's graceful stop (`stop_reader_gracefully`, `device_is_held`): SIGTERM, a grace, then SIGKILL only if the drive is still held. It is the same kill sequence's first step, so it lives beside `free_drive` (the fork's round 30 S25).
    # **525 -> 538** (2026-09-30, the fork's round 30 lap 5 S17): `READER_TERM_GRACE_S` 8 -> 40 s, with the evidence (our filed log's 20 s read, the fork's 11 s) beside the number; `free_drive`'s docstring no longer claims a sanctioned GUI-thread caller.
    # **538 -> 557** (2026-10-05): `running_readers()`, the reader probe the exit check asks, beside the reader names the kill path uses so the two cannot disagree (2026-10-05).
    # **557 -> 565** (2026-10-05): `free_device_holders` says why the rescue's SIGTERM is the first the reader gets (the container boundary, measured 2026-09-07 and 2026-09-09), where it said a signalled reader would have exited, which a 54 s read disproves.
    # **565 -> 834** (2026-10-05, the fork's round 30 lap 9 S28): `second_signal_refusal`, the predicate that keeps the rescue and the shutdown stop from sending a native cyanrip our cancel already reached its second SIGTERM, and `term_unsignalled_holders` / `device_holders` / `parse_fuser_pids`, which ask `fuser` who holds the drive before signalling. Beside `free_device_holders` and `stop_reader_gracefully` because it is the first step of the same kill sequence (rule #3's one scoped exception); the most of it is the docstrings saying why each path is safe.
    # **834 -> 838** (2026-10-06, TASKS A4 "Fold the hardware-only checks into the closing run"): the one `term_unsignalled_holders` arm that returned with no line (no holder, after a cancel that reached a process) now logs its outcome, because `sigterm-world` reads the outcome from the log and a silent arm reads as no rescue.
    # **838 -> 839** (2026-10-27, external review item 3.3): `encoding="utf-8"` on each text-mode subprocess pipe, so the child's bytes are decoded as UTF-8 under any locale; one keyword per call, swept by `tests/test_inbound_text.py`.
    # **839 -> 842** (2026-11-03, review B9): the rescue's docstring says its SIGTERM reaches every holder of the node and points to where that is argued, with the precondition that this app is never one.
    # **842 -> 1002** (2026-12-05, TASKS R245): `free_drive`'s device-scoped step asks fuser who holds the drive and SIGKILLs each holder by `kill(2)`, naming it (`describe_process`, `kill_holders_by_name`, `FreedHolders`), and never this app or a reader Platterpus started (`spare_groups`); the broad name-matched kill no longer runs over a spared reader. Rule #3's one scoped exception lives here, so its narrowing does too.
    # **1002 -> 1004** (TASKS R357 (2026-12-14)): the SIGKILL paragraph says the footer comes at the end of cyanrip's normal path, not from `atexit` (which only unlocks the tray); the rescue's wait lives in `cancel_rescue.py`.
    # **1004 -> 1019** (2026-12-16, TASKS R377): `term_unsignalled_holders` takes a `spare`, the rescue's rule for which holder it may signal: a holder it gives a reason for is named and left alone, and with one the blind `fuser -k` is never used (it cannot leave one holder out); the "left alone" outcome and its log line. The rule itself (the cancelled rip's own record) lives in `cancel_rescue.py`; the one per-holder kill loop stays here, so the second-signal refusal has one home.
    # **1019 -> 1035** (2026-12-27, TASKS R428): `force_stop_drive` kills each holder by PID through `kill_holders_by_name`, as `free_drive` has since R245, so a tray question of ours that is out is never SIGKILLed with the reader; the blind `fuser -k` stays for a fuser that names no PID.
    "drive_control.py": 1035,
    # **488 -> 447** (2026-09-24, the sweep that retired the old ripper's name): down: the old ripper's config reader, kill pattern or reference line was removed.
    # **447 -> 452** (2026-10-05): `DriveProfile.read_rate`, the drive's measured reading speed the up-front rip estimate rests on (operator, 2026-10-05).
    # **452 -> 458** (2026-11-12, TASKS R53, the cache check once per drive): `cache_defeat_release`, the firmware a verdict was measured under, beside the verdict it qualifies; `release` is rewritten on every sighting, so it cannot say the firmware changed since.
    # **452 -> 464** (2026-11-13, each drive rips at its own read offset, the owner's rule of 2026-11-12): the new `GLOBAL_CONFIG` offset source (the one global offset of older versions, handed once to its drive) with its confidence and label, and the module docstring now says the selected drive's record IS the offset a rip applies.
    # Both changes merged 2026-11-13: measured 470 lines after the merge.
    # 2026-12-24 (TASKS R322, what a drive does when asked for C2): +4.
    "drive_profiles.py": 547,  # 2026-12-28 (TASKS R457): +5, `DriveProfile.speed_answer`.  # +37 2026-12-03: the offset record names its discs and a second disc confirms; the profile keeps declarations and the cache probe and time (R250, R152, R163); +31 2026-12-05: the profile's `measured_with` and `last_review`, and `has_measurements` (R310)
    # Raised 1450 -> 1490 on 2026-09-04, deliberately. The addition is the
    # tri-state `_status_line` honesty fix: an EAC-format log must not print
    # "Copy OK" under a track whose own re-reads disagreed. The renderer is the
    # only place that can know both facts at once, so moving it out would put
    # the verdict in one file and the evidence it is drawn from in another --
    # the same reason the decision table above stays with its observations.
    # 1490 -> 1535 (2026-09-06): the UTC-offset marker. Most of the growth is
    # the docstring saying why the fix is ADDITIVE — a naive timestamp must
    # render byte-identically because real EAC carries no zone, so the next
    # person to "tidy" this into an unconditional suffix breaks parity.
    # **1535 -> 1576 on 2026-09-10** (log-verification race, above): the
    # ripper's own completion record — `Rip completed:` and `Interrupted
    # at:` — which this document held in its parsed input and dropped, while
    # printing "this log carries no end-of-rip summary" over a six-line
    # summary. Rendering rows belongs with the renderer; the growth is the
    # two rows and the tri-state that keeps a footerless log silent here.
    # **1576 -> 1574 on 2026-09-25**: the one-frame AccurateRip wording moved to
    # `one_frame_match`, agreed in round 27; the narrowing assert it needs is two
    # of the lines kept.
    # **1574 -> 1579 on 2026-09-25**: `46a522e` (that one-frame wording, HELD until the
    # fork's round-27 lap 4) is reverted on the session branch so a merge cannot carry it
    # onto `main`; this is the renderer's own wording code coming back. Reverting the
    # revert returns it to 1574.
    # **1579 -> 1640** (2026-09-25, D16, KDD-38: metadata may not forge a log signature): `_defuse_signature_lines` and `render_eac_style_log_and_defused`, which returns the rewritten lines for the report; the old entry point is a thin wrapper, so no caller changed.
    # **1640 -> 1635 on 2026-09-26**: the fork released round 27 lap 4 with these words
    # (the summary accepted, the per-track line in the amended form `46a522e`
    # already carried), so the revert is reverted and the wording code leaves again.
    # **1635 -> 1764 on 2026-09-28** (the Full run's F5): the incomplete-rip banner
    # names the track a cancelled rip was reading as partly read, and counts against
    # the tracks the rip was asked for (`_requested_subset`, `_absent_tracks_sentence`,
    # and the "RIP STOPPED" branch for a complete selection). It is this document's
    # own banner, so it stays beside the renderer; most of the growth is the comments
    # saying which record each number comes from.
    # **1764 -> 1779 on 2026-09-28** (handshake round 29 lap 1 S31): the first line
    # no longer begins "Exact Audio Copy". The code change is one string; the growth
    # is the comment beside `_BANNER` giving the reason (the first-words misfiling,
    # KDD-24's no-forging line) and naming the parser table that must learn any
    # rewording. The reason belongs beside the line it explains.
    # **1779 -> 1832** (2026-10-05, TASKS.md, *Found while integrating*, item 1): `_reread_shortfall`, the Copy CRC caveat for a track at the repeat limit worded by how many reads its log proves agreed, where every such track read "re-reads did NOT agree" (false of the round-28 Full run's track 5). Most of it is the docstring: the three cases, and why no Test CRC is built from the reads that agreed. It is this document's own sentence, so it stays beside the renderer.
    # **1832 -> 1873** (2026-10-05, our round 30 lap 8 S20, accepted in the fork's lap 9 S26): `UNVERIFIED_SKIPS_VERDICT`, the per-track verdict for a track paranoia skipped on that AccurateRip did not confirm, where it printed "Copy OK" (track 18 of the 2026-10-04 run), and the precedence over the re-read verdict stated in `_status_line`. The verdict is this document's own line, so it stays beside the renderer.
    # **1873 -> 1894 (2026-10-07, round 31 lap 1 S27)**: the Gap handling row reads
    # the fork's proposed `pregap of track N unknown` line and says the pregap was
    # undetermined, instead of turning an unknown into "Appended" or "Not detected".
    # **1894 -> 1924 (2026-10-07, auditing eac-parity.md Part D)**: D16's guard also
    # rewrites metadata shaped like EAC's or XLD's first line (`EAC extraction logfile
    # from`), which OPS's checker accepts a log on, found anywhere in it.
    # **1924 -> 1939** (2026-10-21, TASKS R13): a data track's block gets no AccurateRip line, and the status report counts audio tracks; both are comments saying why, at the lines they govern.
    # NEW (2026-10-21, TASKS R44, the fork's `.25`): where paranoia reported read
    # errors and skips, one job: the three `/10` fields of a `track_state` row read
    # tri-state and bounded (head and tail, every drop counted), the report block
    # with the drop counts beside each list, and the two findings' wording. The
    # long docstring is the fork citations behind each field's meaning; splitting
    # the findings off would separate a sentence from the rows it reads, as in
    # `isrc_provenance.py`.
    # **400 -> 404** (2026-10-26, TASKS R48, `/11`): each row carries the record's `kept_read_began` and its state beside the reads, from `TrackIsrc.record`.
    # **404 -> 415** (2026-11-04, the fork's round 38 lap 1, `.29` proposed): the `/12` record's `block_crcs` in each per-track row beside `kept_read_began`; the reading is `record_block_crcs.py`.
    # **415 -> 422** (2026-11-05, the fork's `.30`, round 38 lap 8 S16 and S17, our lap 9 S10): the row's four `/13` `distinct_reads` keys, built by `record_reads.report_entries`.
    # **422 -> 465** (2026-12-03, TASKS R131): each row says whether a later pass re-read the track and which read its files hold (`reread_by_later_pass`, `kept_read`), from the worker's `retried_tracks` through `verified_read_chase.kept_read`; `kept_reads_by_track` and the docstring paragraph saying why. The row is built here, so the fact beside it is.
    # **422 -> 425** (2026-12-03, our round 44 lap 4 S9: `.37`'s reworded lines read in both forms): the row's `/15` `failed_reads` and C2 keys, built by `failed_reads_report.report_fields`.
    # **-> 468** (2026-12-03): the round 44 branches' changes to this module, merged.
    "error_positions.py": 567,  # 2026-12-16 (R49, `/17`): +7, each row's `stopped_on_request` and `stopped_read` with their states, read by `record_track_v17`.  # TASKS R44 (2026-12-16): +92, the three damaged-disc defects: a row's counts from paranoia's counters (`TrackReads.counted`, `counts_from`), distinct sectors (`sectors`, `sectors_listed`), the securing pass's record as the block's `securing_pass` (`report_block` split into `_block`, `findings` into `_pass_findings`), the sentence on counters and distinct sectors, and the module docstring's account of each.
    # **1924 -> 1957** the 2026-10-21 known-fixes item 3: the `Read stability` line names skipped tracks AccurateRip did not confirm (`_listed_tracks` shared by both lines), and the comment on why the disc-level health sentence stays verbatim until the round 36 handshake.
    # **-> 1972** (2026-10-21): the entries above landed together on one branch.
    # **1924 -> 1952** (2026-10-21, TASKS R7, the verified-read chase): `_verified_reread_line`, the status-report line naming each track whose file is a single re-read AccurateRip verifies, beside the interrupted-pass line it mirrors. The decision and the reads live in `verified_read_chase.py` and `workers/verified_read_run.py`.
    # **-> 2000** (2026-10-21): the entries above landed together on one branch.
    # **2000 -> 2027** (2026-10-26): `_accurate_stream_row`, the `Utilize accurate stream` row carrying the drive's `.26` declaration as not determined, never a Yes; one row's rule beside the rows it sits among.
    # **2027 -> 2112** (2026-10-26, the owner's EAC-parity plan of record, row 8): never "Copy OK", "confirmed across N secure re-reads" or "No errors occurred" over a track AccurateRip contradicts. `CONTRADICTED_VERDICT` (EAC's own "Copy finished"), the `Proof:` row, the Copy CRC note, and `_health_lines` (EAC's "There were errors" with the ripper's count on a labelled line, the round-36 S11 shape). The rule is `verdict.track_accuraterip_contradiction` and the Proof row's words are `track_proof.py`; what stays here is this document's own lines.
    # **2112 -> 2117** (2026-10-26, plan of record row 9): every audio track block carries a `Proof:` row naming which proof its copy has; the wording and the decision are `track_proof.py`, and `_verified_reread_line` reads the chase list through the same helper.
    # **2117 -> 2123** (2026-10-26, `.27`, round 36 lap 8 S21): the not-determined `Pre-gap length` row names what the search saw; the wording is `pregap_search.describe`.
    # **2123 -> 2189** (2026-10-26, the fork's round 36 lap 10 S11, TASKS R81): a track OUR proposed time limit stopped is worded by that limit, never as reads that disagreed: `_stopped_by_time_limit`, its own `Read stability` line, the verdict line, and `_agreement_clause` split out of `_reread_shortfall` so both wordings share it. The limit itself is read in `reread_limit.py`.
    # **2189 -> 2217** (2026-10-26, peer review 2.5): `_screen_rows`, every row through `inbound_text.screen_line` at the one place the rows are joined, so a value holding a line break cannot add a row above the checksum. It belongs at the join it guards.
    # **2217 -> 2220** (2026-10-27, external review item 3.4): why the zone-less strptime fallback stays naive (ruff DTZ007).
    # **2220 -> 2229** (2026-11-03, TASKS R62, who cancelled a rip): `cancelled_by` threads from the renderers to `_interrupted_securing_line`, which no longer says "you cancelled the rip" for a cancel the user did not make; the words are `cancel_cause.py`'s.
    # **2220 -> 2239** (2026-11-03, TASKS R59 (b), run C of 2026-10-22): the health of the reads the album keeps, when every counted error was in a read the album replaced. The placement lives in `replaced_read_errors.py`; only the plumbing is here: `_health_lines` takes the placement and prints EAC's sentence for the reads kept with the line of ours beside it; the kwarg runs through the three render entry points.
    # **2239 -> 2268** (2026-11-03, TASKS R51: the EAC-layout log is written before CTDB answers): `ctdb_result` runs through the three render entry points to each track block's `Proof:` row, so the log is rendered again with CTDB's per-track answer.
    # **2277 -> 2282** (2026-11-03, TASKS R114, a first pass a securing read replaced keeps its own -Z verdict): the Copy CRC note adds the first pass's clause; the words and the slot live in `first_pass_reread.py`.
    # **2277 -> 2278** (2026-11-03, TASKS R112, review A1/A2/B1 of that day's Full run: one verdict for a track AccurateRip contradicts, on every surface): `_health_lines` asks `verdict.accuraterip_contradictions` and takes `DISC_HAD_ERRORS` from `rip_health`, which the report's `health_status` shares.
    # **2283 -> 2295** (2026-11-04, the fork's round 38 lap 1, `.29` proposed): the undecided pre-gap's range in the not-determined row (S8) and the `Filtered:` note beside a track's proof (S7); the wording is `ripper_track_notes.py`.
    # **2295 -> 2300** (2026-11-04): the same row decides the Gap handling row as unknown does, so the log never claims appending for a pregap cyanrip did not decide.
    # **2300 -> 2245** (2026-11-11, round 39's G3): down: the per-track verdict and its constants moved to `eac_track_verdict.py`, while the `Record:` row and the record's plumbing came in.
    # **2245 -> 2248** (2026-11-26, the owner's relay: 0.7.131 must read `.36`'s `Appended:` in samples): the padded-track line names a part-frame span in samples.
    # **2248 -> 2263** (2026-11-26, the fork's round 43 lap 1 S60: today's `Appended:` counts frames reached, not silence; `Prepended:` was never read): the padded-edge lines state the ripper's own units, for both edges.
    # **2263 -> 2271** (2026-12-03, TASKS R192): a note under the TOC for an end sector `.35` says it cut by assumption (`Session gap:`), in `session_gap.end_sentence`'s words; the TOC is drawn here.
    # **2263 -> 2075** (2026-12-03, TASKS R219): down: the Gap handling row and its decision table moved to `eac_header_rows.py`, which names an undecided track instead of reading undetermined for the whole disc.
    # **2075 -> 2082** (2026-12-03, TASKS R220): the header takes its encoder line from `eac_header_rows.encoder_lines` (cyanrip, and host flac only for a repaired track) in place of the host flac/metaflac versions, with the comments at both ends corrected.
    # **2082 -> 2100** (2026-12-03, TASKS R44): the `error_positions` block runs through the three render entry points to each track block, which places EAC's `Suspicious position` lines after the pre-gap; the lines themselves are `eac_error_positions.py`.
    # **-> 2108** (2026-12-03): the round 44 branches' changes to this module, merged.
    # **2108 -> 2115** (2026-12-09, the fork's round 45 lap 9 S9): `.38`'s `Pregap re-read:` line, read by `pregap_reread.py`; the unknown pre-gap row says what the re-read came to.
    # 2152 -> 2156 (TASKS R448, a track rebuilt from its reads)
    # 2156 -> 2159 (TASKS R528: a track the ripper may have moved after a bad spot)
    # 2159 -> 2161 (2026-12-29 (TASKS R528, a doubted track's place is settled only where CTDB has it in line with the disc's other tracks): each surface asks `track_place`.)
    "eac_log_export.py": 2161,  # 2026-12-16 (R372, the fork's round 46 lap 3 S5 to S7): +38, a stop on request worded as the person's choice: its own `Read stability` line, the `Stopped on request` line for a track not read whole, the `Copy CRC` words in cyanrip's own, and the status line's flag, beside the time limit's they mirror.  # 2026-12-16 (R379): +18, `speed_figure`, the `Extraction speed` row printing the three decimals cyanrip gives below 0.1x (a 0.030x read printed as 0.0 X), with why. 2026-12-16 (R369): -58, the TOC table moved out to eac_toc_table.py. TASKS R49 (2026-12-16): +20, each track block's `Unreadable:` row and the verdict flag handed to the status line, from the one decision (`unreadable_track.py`; the words are `unreadable_words.py`). TASKS R44 (2026-12-16): +8, the securing pass's rows handed beside the album pass's to each track's `Suspicious position` lines (the lines are `eac_error_positions.py`). R254 (2026-12-14): +11, the `kernel_link` argument through the renderer to the status report's `SATA link` line (its words are `kernel_link.py`).
    # 2026-12-16 (TASKS R372): crossed 300 at 315 with `used_interface`, EAC's
    # `Used interface` row naming the libraries cyanrip `.39` says read the disc.
    # One job still: the EAC-layout header rows that need a decision, beside Gap
    # handling and the encoder line.
    "eac_header_rows.py": 315,
    # 885 -> 905. The gzip container is now opened explicitly so its header
    # timestamp can be zeroed, and the comment above it is the reason the next
    # reader needs: a one-second reproduction window looks like a flaky test,
    # and without the note someone reverts the fix to quiet a rerun. Raised
    # deliberately; the module is still one responsibility.
    # **906 -> 923 on 2026-09-10**: the manifest's `build` row. A version
    # names a release and a commit names the tree that ran; this file
    # printed only the first, so the cyanrip fork's round-16 lap 9 filed our
    # pin as unknown — while the commit sat in the bundle's own application
    # log the whole time. The row belongs in the function that writes the
    # manifest, and the growth is mostly the paragraph recording that it is
    # read from `build_fingerprint()`, the same source the banner uses, so
    # the two cannot disagree.
    # **923 -> 967 on 2026-09-13** (+44), for the middle-elision fix and the
    # reasoning behind it. The growth is almost entirely the docstring of
    # `_member_component`, and it belongs there rather than in a doc because the
    # function is four lines of string slicing whose *cut direction* is the whole
    # point: `cleaned[:64]` looks obviously correct and silently removed the build
    # tag from every album folder over 64 characters, then manufactured a
    # collision between two rips that differed only in a trailing suffix.
    #
    # A reader who trims the comment will re-introduce the tail-cut, because the
    # tail-cut is the version that looks tidier. That is what this ratchet's own
    # note means by growth that genuinely belongs.
    # **967 -> 1023 on 2026-09-17**: `_expected_ripper_build()` and the manifest
    # line it feeds. The bundle recorded what RAN and never what the session was
    # FOR, so 277 files could describe a run on the wrong ripper without a word of
    # alarm — and the approval field said "approved", which was true of our record
    # and exactly wrong as an answer to the question a reader was asking. The
    # helper belongs here because the manifest is this module's product; splitting
    # it out would put the sentence and the reason for the sentence in two files.
    # **1023 -> 1020 (2026-09-24): it SHRANK.** The expected-build line asks
    # `accepted_rig_builds` instead of re-deriving it.
    # **1020 -> 1051** (2026-09-27, TASKS the `-j` rows): `files`, a single-file channel under the STRICT set, for cyanrip's `-j` record, which stays in the rips root where no album-folder walk can reach it; a named file that is not there is a manifest row. It belongs beside the other channels because `_collect`'s order is the byte budget.
    # **1051 -> 1078** (2026-10-14, the fork's round 32 lap 9 S8): each included member's SHA-256, computed where its bytes are written (a `BundleEntry` field and the two constructions that fill it). The manifest block that renders the hashes went to `bundle_integrity.py` instead; the hash itself has to be taken from the bytes `_write` was handed, so it lives beside `_write`.
    # **1078 -> 1161** (2026-10-14, the fork's round 32 lap 9 S10): home-folder paths replaced at export. The replacement and its manifest block live in `export_redaction.py` and `bundle_integrity.py`; what stays here is what must sit where a member is written: the five `BundleEntry` fields that record what changed, the one constructor both routes share, the replacement placed before the budget, the write and the hash, and the manifest rendered twice so it can count its own paths.
    # **1161 -> 1189** (2026-10-16, TASKS R16): the bundle passes this machine's hostname and the owner's names (from the list outside the repository) to the export's redaction, records the hostname and name counts per member, and redacts its own manifest for all three. Finding and replacing them is `export_identity.py`; this is where the bundle's members are written.
    # **1189 -> 1194** (2026-11-03, review B8): `late_text`, text rendered from the entries after every file is judged, so the session's SOURCES.txt and MANIFEST.txt are one account.
    # **1194 -> 1225** (2026-11-26, TASKS R200, the fork's round 42 lap 5 S6: the bundle a run names is kept until the next run's): `RUN_BUNDLE_MARKER`, `mark_run_bundle`, `run_bundle_named` and `build_bundle`'s `run_bundle`.
    # **1304 -> 1324** (2026-12-21, TASKS R407, the owner's word "Hide it from now on"): a drive's serial number masked in every member. The masker is `drive_serial.py` and its manifest block `bundle_integrity.drive_serials_section`; what stays here is what must sit where a member is written: the two `BundleEntry` fields that record it, the `serials` seam a test passes its own through (this machine's drive profiles' otherwise), and the section's one call.
    # 1325 -> 1336 (a test cut short gets its file to send, TASKS R510)
    "evidence_bundle.py": 1336,  # 2026-12-27 (TASKS R462): +1, the problem log's backups are let into a bundle.  # R355 (2026-12-14): +40, every album folder's logs before any report, and a test run's own larger budget, both where the budget is spent. R270 (2026-12-05) 1262 -> 1264: every bundle carries the drive-speed history, and a run's own bundle the settings, components and diagnostics
    # +22 on 2026-09-04: the measurement behind the relabelled pair line. The
    # line is one f-string; the rest is the docstring recording that the
    # 2026-09-03 diagnostics header named the approved build for a session that
    # ran a different one. The evidence belongs beside the renderer it explains.
    # 513 -> 526 (2026-09-06): `APPROVED_BY_ROUND` 14 -> 15 and
    # `APPROVED_FOR_PLATTERPUS_VERSION` 0.6.28 -> 0.6.37, each with the record
    # it was read from. These two constants went stale for two releases once
    # and stamped the wrong round into every archival log; the provenance is
    # the point, not decoration.
    # **526 -> 547 on 2026-09-12** (+21), when round 17 closed: `APPROVED_BY_ROUND`
    # 15 -> 17 and `APPROVED_FOR_PLATTERPUS_VERSION` -> 0.6.46. Both carry the two
    # things a later reader needs and cannot reconstruct: why 16 is SKIPPED (it
    # approved a pin the fork never published, so crediting it would name a pairing
    # nobody could install), and why the app version stays 0.6.46 while the release
    # carrying it is 0.6.47 (the round approved that pair; 0.6.47 is our own
    # between-rounds change, which this constant's docstring already says is ours to
    # make). A bare 15 -> 17 would read as an off-by-one.
    # **547 -> 563 on 2026-09-13** (+16), when round 18 closed: `APPROVED_BY_ROUND`
    # 17 -> 18 and `APPROVED_FOR_PLATTERPUS_VERSION` 0.6.46 -> 0.6.47. Raised
    # deliberately, and the growth is the same kind as every entry above it: this
    # file is where a round close is *justified*, not merely recorded, and round 18
    # is the first close that moved these constants **without moving the pin** — a
    # reader meeting `18` beside a pin round 17 approved needs the reason on the
    # spot. It also retires the awkwardness the 526 -> 547 note had to explain:
    # 0.6.46 and 0.6.47 are no longer different answers.
    #
    # **If this keeps growing, the fix is a data table, not a smaller comment.** The
    # module is ~40% provenance chain by now; splitting the history into a
    # structure (round, pin, app version, why) would make it iterable and testable.
    # Not done today because a refactor of the approval constants during a round
    # close is the wrong time to move them.
    # 563 -> 571 on 2026-09-14 (+8): the round 18 -> 19 provenance note. **This is
    # the third consecutive round to add ~8 lines of prose here and the note above
    # has now been true three times, so it is promoted from an observation to a
    # queued task** (TASKS.md): the provenance chain is a structure — (round, pin,
    # app version, why) — being stored as consecutive comment blocks, and it grows
    # by one block per round close regardless of whether anything else changes.
    # Still not refactored during a round close, for the reason already stated; the
    # difference is that "not today" now has a row rather than a comment.
    # **571 -> 584 on 2026-09-16 (+13)**: round 20 closed, so both approval
    # constants moved to the pair it reviewed — and the thirteen lines are the
    # reason, not the values. One lap earlier we argued this field should track
    # the shipped version and the fork refused it correctly; the note records
    # that the reasoning did not change, the RECORD did. Without it the next
    # reader sees a constant chasing __version__ and "helpfully" automates it.
    # **584 -> 610 on 2026-09-18 (+26)**: round 21 closed, so both constants moved
    # again — and once more every one of the lines is reasoning, not values. Two
    # facts needed recording where a future reader will look for them. Round 21 is
    # the first approval of `fe4d2c4` backed by hardware on the round's OWN subject
    # (rounds 18-20 re-approved it on evidence that predated them), and the first
    # attempt at that hardware was **void** — 247 of 247 green on the release pin
    # while the condition was about the test pin, with the guard for exactly that
    # passing because round 16 had widened it when the two pins were the same
    # program. A constant naming *which bilateral GO the pin rests on* is the right
    # place to record that the GO nearly rested on a session about a different
    # binary. The queued refactor still stands and this is still not the commit for
    # it: a round close is when the file is being read, not when it should move.
    # **610 -> 619 (round 22 close, 2026-09-21).** `APPROVED_BY_ROUND` 21 -> 22 and
    # `APPROVED_FOR_PLATTERPUS_VERSION` 0.6.50 -> 0.6.51, with the paragraph saying
    # where each came from: the app version is read from the PEER's closing lap,
    # and round 22 is the first approval in four rounds to move the pin rather than
    # re-approve it. Same judgement as the entry above -- a round close is when this
    # file is read, not when it should be split.
    # +13 (round 24, 2026-09-23): the approval record moves to round 24 / 0.6.53,
    # and says why the peer lap of record is their lap 1 — under v5 our gate closes
    # on OUR lap, so there is no later peer lap for the app version to be read from.
    # **651 -> 661 (round 25 closed, 2026-09-23)**: `APPROVED_BY_ROUND` 24 -> 25 with
    # why a round that reviewed TEXT re-approves the same pin, and the app version
    # read off their closing lap as the rule requires.
    # **661 -> 674 (2026-09-24)**: the retired-pin sentence can now say "no test pin
    # is in use now" and name the build under review, instead of naming round 21's
    # pin as the current one (§5.bq).
    # **674 -> 683 (2026-09-24, round 26 close)**: the approval record moved to round
    # 26 for 0.6.55, with the provenance the record's own rule requires beside it.
    # 683 -> 693 on 2026-09-26: round 27's approval (0.6.60, round 27) and why a quick
    # run approves the build without having exercised `.16`'s two changes.
    # **693 -> 735** (2026-09-28, the round-28 Full run): the approved pair names the app version the record approved, not the running one, and `_running_app_clause` states the running version apart, tri-state; the pair line is this module's own renderer.
    # **735 -> 744 (2026-09-28, round 28 closed on our gate)**: the approval record moves to round 28 for 0.6.61, read off their closing lap as the rule requires.
    # **744 -> 754 (2026-09-29, round 29 closed on our gate)**: the approval record moves to round 29 for 0.6.63, read off their closing lap (round 29 lap 3) as the rule requires.
    # **754 -> 769 (2026-10-07, round 30 closed on our gate)**: the approval record moves to round 30 for 0.6.66b1, and says why the approved pin is the declared `.19` when the closing run ran `.20`.
    # **769 -> 770 (2026-10-07, the 0.6.66 Full run)**: the under-review sentence delegates to `fork_source.pin_under_review_role` instead of carrying its own copy, which said an OPEN round proposed the build.
    # **770 -> 758 (2026-10-07)**: the note-token list moved to `handshake_note`.
    # 758 -> 770 (2026-10-11): round 31's approval, read from their closing lap.
    # 770 -> 783 (2026-10-14): round 32's approval, recorded beside the two constants it moves.
    # 795 -> 804 (2026-10-16): round 34's close moves the approval record to round
    # 34 for `.23` with 0.7.106, recorded beside both constants.
    # **804 -> 813** (2026-10-20): round 35's approval record (0.7.110, round 35), recorded beside its constants, as each round's is.
    # **822 -> 830** (2026-10-28): round 36's approval record (0.7.114, round 36), recorded beside its constants, as each round's is.
    # **883 -> 912** (2026-11-26, TASKS R249 follow-up, the owner's word: offer to rebuild an approved cyanrip compiled without the release option): `rebuild_offer`, the pure decision.
    # 936 -> 937 (2026-12-28, TASKS R517 to R520: a move that keeps one whole copy is asked to stop, setup says up to twenty minutes from one place, and a button's height)
    "handshake_approval.py": 944,  # 2026-12-28 (round 48 close): +7, the approval record names round 48 and 0.7.143.  # 2026-12-26 (round 47 close): +7, the approval record names round 47 and 0.7.141.  # 2026-12-23 (round 46 close): +7, the approval record names round 46 and 0.7.138.  # 2026-12-14 (round 45 close): +7, the approval record names round 45 and 0.7.136.  # +7 2026-12-07: round 44's approval recorded, 0.7.133 and `.37`  # -4 2026-11-30: round 43's approval recorded, rounds 36 to 38's entries folded into one  # +9 2026-11-25: the approval record moves to round 42, 0.7.129, with its record  # +9 2026-11-18: the approval record moves to round 41, 0.7.127, with its record  # +8 2026-11-16: the approval record moves to round 40, 0.7.125, with its record  # +9 2026-11-13: the approval record moves to round 39, 0.7.123, with its record  # 838 -> 848 (2026-11-11): round 38's approval, recorded beside the two constants it moves, as every round's was; 830 -> 838 (2026-11-03): round 37's approval, recorded beside the two constants it moves, as every round's was; 813 -> 822 (2026-10-26, the claude-code-skills review of 2026-10-26, item 2.2): a `-dirty` tag gets its own reason in the unapproved verdict instead of being described as the clean build it names; 783 -> 795 (2026-10-15): round 33's approval, recorded beside the two constants it moves, as every round's was; 770 -> 783 (2026-10-14): round 32's approval, recorded beside the two constants it moves, as every round's was; was 638: +19 for round 23's approval, and WHY the pin stands still while the round and app version move
    # **323 lines on 2026-10-05**, crossing the ~300 heuristic with the first-entry
    # gate. Kept as one module: it is one class, the killable child slot, and the
    # growth is `run()` claiming the gate and the body it wraps (`_spawn_and_wait`);
    # the gate itself lives in `container_gate.py`.
    # **323 -> 324** (2026-10-27, external review item 3.3): `encoding="utf-8"` on each text-mode subprocess pipe, so the child's bytes are decoded as UTF-8 under any locale; one keyword per call, swept by `tests/test_inbound_text.py`.
    # **324 -> 518** (2026-11-05, TASKS R133, the automatic CTDB repair): `run_bytes` (binary children) and `KillableJob` (a cancel that ends a job of several runs) for the CTDB repair; the one killable implementation, so they belong beside it rather than in a second.
    # **518 -> 588** (2026-11-05, the rig's overlapping `cyanrip -I`): the slot tracks EVERY live child (`_live`, keyed by sequence number) so `cancel()` kills each one its watermark covers, and says so in the log when there is none; one implementation of `_deregister` for both run shapes. One class, the killable child slot, so it stays here.
    # **588 -> 599** (2026-12-05, TASKS R245): `live_process_groups`, the groups a slot's live children lead, so freeing a drive can spare a reader we started; beside `live_count`, from the same registry.
    # 621 -> 653 (2026-12-28, TASKS R522: a close ends the programs that check and copy an album)
    # 653 -> 656 (2026-12-29 (TASKS R522): which jobs that write run through it, and why a kill is safe.)
    # 656 -> 690 (2026-12-29 (TASKS R532, issue #738: a disc scan ends when the drive stops answering, not at 300 s))
    # 690 -> 714 (2026-12-29, R532's review: a cancel between two looks, a foreseen refusal, output kept)
    "killable.py": 714,  # 2026-12-28 (TASKS R507): +22, `run(on_line=…)` and its hand-over to `live_read.py`, which holds the reading.
    # **561 -> 582 (2026-09-21).** The User Guide section for the consolidated
    # Setup & Updates window. The guide is prose by definition, and a menu item
    # a user cannot find described in the app is the defect
    # `test_help_documents_the_menu.py` exists to catch — so this growth is the
    # other half of a gate, not incidental.
    # **582 -> 586 (2026-09-22)** (+4): the read-offset bullet became two, because
    # the guide described `read_offset` and `override_read_offset` as one control
    # called "Read offset override" — a name neither of them carries on screen —
    # and the number is inert without the tick-box, which the one-bullet version
    # had no room to say. Found by the new guide-vs-screen sweep, not by reading.
    # **586 -> 587 (2026-09-23)**: a menu path that named no real item now names the
    # real one, wrapped onto a second line.
    # **587 -> 589 (2026-09-24)**: everything an acceptance run makes in ONE
    # session folder (maintainer: *"stop polluting my home folder, keep this all
    # contained to 1 folder"*). The guide says where that folder is.
    # **589 -> 591** (2026-09-24): Accurip 450 is ONE frame, not a pressing. The glossary and the Settings bullet say what matched and name no cause.
    # **591 -> 605** (2026-09-24): the User Guide's acceptance section describes the three run sizes and the baseline, and corrects its old ripper advice.
    # **605 -> 630** (2026-09-24, #37 one home per setting): the User Guide says where each moved setting now lives (Set up drive…, Setup & Updates, the console) and what OK/Apply/Cancel/Restore Defaults do.
    # **630 -> 628** (2026-09-24, the sweep that retired the old ripper's name): down: the old ripper's config reader, kill pattern or reference line was removed.
    # **628 -> 631** (2026-09-27): the Guide says Set cover art from file… is on the disc panel's right-click menu, and that the Tools copy goes in the next release.
    # **631 -> 633** (2026-09-28, the 2026-09-28 Full run's five 2-of-14 rips that said "not in CTDB"): the Settings bullet says a rip of only some tracks is not checked against CTDB, and why.
    # **631 -> 637** (2026-09-28, the `-Z` wording): the User Guide's Max retries, secure re-read and Test & Copy bullets say what `-r` limits and that `-Z N` is N+1 identical reads, under the renamed label.
    # **639 -> 637 (2026-09-28, 0.6.63)**: the transitional Tools entry for Set cover art from file… left, with the Guide sentence that named it.
    # **637 -> 632** (2026-09-30, the unsafe verbs removed on the maintainer's ruling): lowered: the Guide paragraph on the unsafe opt-in became one sentence saying no verb runs arbitrary code.
    # **632 -> 642** (2026-10-06, KDD-41 C4 (b), the unknown-disc acceptance script): the Guide names Tools → Advanced → Run acceptance test with an unknown disc…, which `tests/test_help_documents_the_menu.py` requires of every Tools action; it is the Guide's acceptance section, so it lives there.
    # **642 -> 644** (2026-10-07, KDD-42 W6): the Guide's opening points a new user to Help → Getting started first, as W6 asks of Help → User Guide.
    # **644 -> 643** (2026-10-07, the inert Re-compress FLACs setting removed on the maintainer's ruling): lowered: the Guide's note on the disabled box became one sentence saying there is no compression setting.
    # **643 -> 645** (2026-10-14, the fork's round 32 lap 9 S8): the Guide's acceptance section says the archive's MANIFEST.txt gives every file's SHA-256, so an operator knows the receiver can check each file.
    # **645 -> 646** (2026-10-14, the fork's round 32 lap 9 S10): the Guide says home-folder paths are written as ~, except in signed rip logs.
    # NEW (2026-10-16, TASKS R20 part 2): the two ISRC readings and how they
    # compare, one job: `passed` beside the disc and the files, and whether the
    # option went. Splitting the findings off would separate a sentence from the
    # rows it reads.
    # **324 -> 337** (2026-10-17, round 35 lap 6): `well_formed` reads the code as written, as cyanrip's `.25` check does, and the malformed finding quotes the ripper's reason.
    # **337 -> 347** (2026-10-21, TASKS R44): the one reader of `track_state` hands each row to `error_positions.parse_reads`, so the record is read once for both; `TrackIsrc.reads` and the docstring paragraph saying so.
    # **347 -> 359** (2026-10-26, TASKS R48, `cyanrip-diagnostics/11`): the reader hands each row to `record_track_v11.parse_row` as well, `TrackIsrc.record`, and the block's rows carry `disc_read` and its state. The reading lives in `record_track_v11.py`.
    # **359 -> 366** (2026-10-26, the fork's round 36 lap 10 S12, TASKS R82): the row's `disc_read_meaning`, so `disc image` reads as the image's own file; the words and meanings live in `record_track_v11.py`.
    # **366 -> 371** (2026-11-04, the fork's round 38 lap 1, `.29` proposed): each row's `/12` `block_crcs`, read with the rest of the row by the one reader of `track_state`.
    # **371 -> 385** (2026-11-05, the fork's `.30`, round 38 lap 8 S16 and S17, our lap 9 S10): the one reader of the record hands each row to `record_reads` and the record to `record_drive_declared`, so it is still opened and parsed once.
    # **385 -> 389** (2026-12-03, our round 44 lap 4 S9: `.37`'s reworded lines read in both forms): the one reader of the record hands each row to `record_failed_reads` too, so it is still opened and parsed once.
    "isrc_provenance.py": 406,  # 2026-12-23: +11, `IsrcReading.system`, on both read paths (`cyanrip-diagnostics/18`, round 47 lap 1 S8); the reader is `record_system.py`.  # 2026-12-16 (`/17`): +6, the row's `stopped` keys handed to `record_track_v17`, as each record key is handed to its own module.
    # **646 -> 651** (2026-10-16, TASKS R20 part 2, round 35): the User Guide's `Disc ISRC` entry.
    # **651 -> 661** (2026-10-20, the owner's word "yes, read twice by default"): the User Guide entry for the second-read setting, saying what 'reads agree' does and does not prove.
    # **661 -> 664** the 2026-10-21 known-fixes item 12: the amber banner's help says a disc with some matches is in AccurateRip and names the tracks that differ.
    # **661 -> 664** (2026-10-21, TASKS R43): the whole-disc offset sweep: a match names its offset and a no-match the range tried; the sweep itself is in `ctdb/sweep.py` and the matching in `ctdb/matching.py`.
    # **-> 667** (2026-10-21): items 3+12 and R43 each added 3 lines of help text; both landed on one branch.
    # **667 -> 668** (2026-11-03, the WAV warning): the Output format help says WAV keeps basic tags only, naming them, where it said WAV has none.
    # **668 -> 678** (2026-11-05, TASKS R133, the automatic CTDB repair): the User Guide's entry for *Repair from CTDB after a rip*.
    # **678 -> 681** (2026-11-12, TASKS R53, the cache check once per drive): the User Guide says the wizard measures the cache by itself once per drive, and names Skip check and Re-analyze cache.
    # **681 -> 682** (2026-11-17, UX review of 0.7.127), W2: *How it's wired* moved from second to last section, with one sentence saying a reader never needs it to rip.
    # **682 -> 694** (2026-11-23, TASKS R180, UX review S1 and S2): the User Guide's paragraph on Settings' four groups, the Read offset row's **Set up drive…** button and the ◆ on the rows a Goal sets.
    # **682 -> 699** (2026-11-23, UX review of 0.7.127, TASKS R179/R181): the User Guide describes the one track list and its Verified column, the hidden AccurateRip and CRC columns, the reconciled verdict line, the one progress bar and Disc details, in place of the Tracks tab it described.
    # **711** on the merge of R180 and R179/R181 (2026-11-23): both paragraphs, as above.
    # **711 -> 724** (2026-11-23, TASKS R188, merged onto the above): the acceptance section describes the Run tests screen's three tabs and the box under the choice, and the start-up settings' new home; the unknown-disc run is a pre-built test now, not a menu item.
    # **724 -> 730** (2026-12-03, TASKS R201-R203): the User Guide names the three new Settings rows (Disc image, Pre-emphasis, HDCD), which every Config field must be (`test_user_guide_currency.py`).
    # **730 -> 737** (2026-12-03, TASKS R205): the guide's *Unsure positions* section, which every Tools action must have (`test_help_documents_the_menu.py`).
    # **737 -> 757** (2026-12-04, TASKS R260): the guide says what Full now runs, how it asks for each disc and how to end the census, and names the four bundles.
    # R264 (2026-12-04) 757 -> 759: name each menu item exactly and stop promising rips are safe; R264 (2026-12-04) 759 -> 760: add app shortcut asks first, so it is a normal-size button
    # **757 -> 760** (2026-12-04, TASKS R262): the Guide says the test-script console's Run starts a test session.
    # **760 -> 764** (2026-12-04, TASKS R262): the Guide describes Change cyanrip build….
    # **764 -> 767** (2026-12-04, TASKS R262): the Guide says Check for updates answers for Platterpus and cyanrip in one reply.
    # **-> 770** (2026-12-04, r45-buttons merged with the session branch): R262's changes and R261/R264's together.
    # **770 -> 771** (2026-12-04, TASKS R263): Run tests' lengths are the list's, worked out (the Full acceptance run's at the rig's speed); the typed bundle lengths left.
    # **771 -> 784** (2026-12-05, TASKS R207): *Unknown discs* describes Rip → Find the release by hand…, its three ways to ask, the fit column's marks and the question before a misfit.
    # R270 (2026-12-05) 780 -> 782: every closing line names the one folder of files to send; the nothing-to-send dialog points nowhere else
    # Merged 2026-12-05: R270 and R207 both grew it; the real count after the merge.
    # **771 -> 802** (2026-12-05, TASKS R277, the owner's word to make the Full acceptance run test everything it can): the Guide says Full asks for an unknown disc and re-reads the damaged one, how to skip the unknown disc, the run's by-hand moments as one recipe (gap G23, R296: R1's quiet half hour, X7's prompt, Z1's empty tray, the after-run suspend, restart and power-off), and what the Full acceptance run cannot do.
    # Merged 2026-12-07: R277 on top of R270 and R207; the real count after the merge.
    # **-> 809** (2026-12-07): r45-checkrip merged; R204's *Checking an old rip* section (771 -> 785 on its branch) beside the above.
    # Merged 2026-12-07: R204 on top of R277; the real count after the merge.
    # **826 -> 827** (2026-12-07, round 44's close): with `.37` approved and still the build under test, the Full run's A/B comparison sections skip, so the Guide gives both figures, 16 to 25 hours and 17 to 27 while a newer build is tested.
    # Merged 2026-12-07: round 44's close on top of R204; the real count after the merge.
    # (r45-resetup) merged 2026-12-07 with TASKS R310: +17, the User Guide on the drive review
    # **771 -> 778** (2026-12-05, TASKS R211): the Guide says what Submit this disc ID to MusicBrainz does, and that nothing is sent until you submit it.
    # **778 -> 780** (2026-12-05, TASKS R245): the Guide says freeing a drive stops only what holds it, never Platterpus or its own drive check, and the log names what it stopped.
    # **-> 786** (2026-12-05, TASKS R210): the Guide's Settings list says what Embedded cover art size does, and that the saved cover file keeps the original.
    # **786 -> 793** (2026-12-05): the Guide's Settings list says what rip on insert does and when it never starts (TASKS R214).
    # Merged 2026-12-07 (r45-quickwins with main): both branches grew it; the real count after the merge.
    # **795 -> 814** (merged 2026-12-07: TASKS R216-R218's Guide text (Output format's four new formats, Also make, Playlist) with R207 and R270)
    # **814 -> 820** (2026-12-07, TASKS R217: the Guide's Opus bitrate and Vorbis quality)
    # Merged 2026-12-07 on r45-batch (r45-resetup, r45-quickwins and r45-outputs on round 44's close): the real count after the merge, 841 -> 905.
    # **1183 -> 1188** (2026-12-28, TASKS R468): what the repair saves is said beside the repair it saves with.
    # 1197 -> 1200 (2026-12-28, TASKS R508: where the app's logs and their copies are, asked of `log_copies` or said in its one place.)
    # 1200 -> 1204 (a test cut short gets its file to send, TASKS R510)
    # 1204 -> 1207 (the clean-up covers what the app does not need and says what it leaves out, TASKS R509)
    # 1207 -> 1209 (Force stop says what it can cost, TASKS R511)
    # 1209 -> 1210 (Force stop says what it can cost, TASKS R511)
    # 1210 -> 1216 (TASKS R513, R515: what `.42` keeps of a killed rip)
    # 1216 -> 1221 (TASKS R448, a track rebuilt from its reads)
    # 1236 -> 1239 (2026-12-29 (TASKS R523): the New release, short test and its two steps.)
    # 1244 -> 1246 (TASKS R528: the help names the table's new status)
    "help_content.py": 1246,  # 2026-12-28 (TASKS R165): +2, Run tests says when a newer Platterpus is out, and a run names its failed sections.  # 2026-12-28 (TASKS R176): +3, what the catalogue number row is and when it is there.  # 2026-12-28 (TASKS R507): +5, the two presses of the drive's button, and which one opens the tray.  # 2026-12-28 (TASKS R476, R482): +3, what happens when the next disc goes in early, and when a copy is open at uninstall.  # 2026-12-28 (TASKS R474): +1, reads that agree beside read errors turn the result amber.  # 2026-12-28 (TASKS R473): +1, the press-the-button request says to leave the disc in.  # 2026-12-27 (TASKS R462): +6, where the problem log is, and what to do after a crash.  # 2026-12-27 (TASKS R458): +1, a stable cyanrip build is not always an approved one.  # 2026-12-27 (TASKS R427): +3, the Guide says what Get the cover does.  # 2026-12-27 (TASKS R454): +4, what of the clean-up is deleted, what starts unticked, and the longest run measured.  # 2026-12-26 (TASKS R446, R445): the Guide's section on Clean up old files, less the rips box's words.  # 2026-12-24: +1, the Guide says the same of the tray (the fork's owner guide found it).  # 2026-12-24 (TASKS R172, R194): the Guide says whose speed a test's length is worked out at, and gives the lengths at today's; 2026-12-21 (TASKS R405, KDD-53): +4, *Reporting a problem* says the copied block shows home folders as `~` and the computer as `host`, and that a report bundle keeps a home folder only in its signed logs.  # 2026-12-24 (TASKS R419): +9, what a test does when its drive goes away.  # 2026-12-24 (TASKS R418, a drive that goes away): +8, Troubleshooting says what "is not answering" means and what to do.  # 2026-12-24 (TASKS R425): +2, Settings' Cover art says how often the app asks when the connection fails.  # 2026-12-24 (TASKS R346): +7, Troubleshooting says why a Platterpus window took the keyboard after an update restarted the app, and what to do.  # 2026-12-21 (TASKS R405, KDD-53): +4, *Reporting a problem* says the copied block shows home folders as `~` and the computer as `host`, and that a report bundle keeps a home folder only in its signed logs.  # 2026-12-19 (TASKS R388, the Full run asks for discs by what they are): +4, the User Guide's Full run says what it asks for in generic words, any order, and the damaged-disc button.  # 2026-12-17 (TASKS R385): +4, a Picard from the app store counts and the uninstaller keeps it; (TASKS R384): +1, More says a failed install shows the installer's whole message under its row. 2026-12-16 (TASKS R49, Stop this track on cyanrip .39's --stop-track-file): +13, the Guide's Stopping a rip says what Stop this track does and when it is greyed out, and Troubleshooting points to it.  # 2026-12-16 (merge of R314-R316 and R292, R225, R137 into 0.7.138): the real count after the merge, R292's link to the reinstall procedure, R314's guide pictures and R315's chart sentence beside R352's, R43's and R318's rows.  # 2026-12-16 (merge of R352 into 0.7.138): the real count after the merge, R352's Lyrics row in the Guide beside R43's, R318's, R213's and R212's.  # 2026-12-16 (merge of R43 into 0.7.138): the real count after the merge, R43's Guide rows (the CTDB row, Max retries' time bound) beside R318, R213 and R212's.  # 2026-12-16 (merge of R318, R213 and R212 into 0.7.138): both, the real count after the merge. 2026-12-16, TASKS R212: 1053 -> 1057, the Guide says Picard can look a disc up from the EAC-compatible log, and when not. 2026-12-16, TASKS R213: 1046 -> 1053, the Guide says which classical tags are written and when. 2026-12-16, TASKS R318: 1042 -> 1046, the Guide's AAC and AAC bitrate. 2026-12-16 (merge of R49 and R362): both, the real count after the merge. TASKS R49 (2026-12-16): +3, the Guide's results section names the Status word "⚠ Unreadable on this drive" and what its tooltip holds. 2026-12-16: 1042 -> 1053, TASKS R362: the Guide says your turns come first and the run ends by itself, where X7's press and Z17 fall, and that Close the console mid-rip is its own test, run after the Full run. 2026-12-14 (merge of 0.7.137's cover and tags work): both, the real count after the merge. 2026-12-14: 1012 -> 1020, R351: the Guide says how to see every tag, before and after the rip. 2026-12-14: 1005 -> 1012, R350: the Guide says where the front cover shows and what its line says. 2026-12-14: 973 -> 1005, R290: the Guide lists every pre-built test, one line each, built at render time (prebuilt_test_lines at TESTS_TOKEN). 2026-12-14: 951 -> 973, R294: WHERE_TO_SEND, the one sentence saying where a bundle goes, and the Guide's two places that send one say it. 2026-12-14 (merge of 0.7.137's harness and menus work): both, the real count after the merge. 2026-12-14 (R348): 956 -> 960, the Settings section names the Updates offered row and says the offset is changed from the menu bar, not a button. 2026-12-14 (R348): 955 -> 956, the Guide's map of the menus and the window rule replace its Setup & Updates section. 2026-12-14 (R282): +3, the Guide describes Settings' tabs. 2026-12-14 (R281): +1, the Guide says not yet approved (the report says unapproved). 2026-12-14: +2, the fork's A: the Full run's paragraph names the alternating census. 2026-12-14: +4, the fork's T3: By hand names R4's quiet hour and the time it adds. 2026-12-14: +5, R353: the By hand section names the two notice windows. 2026-12-14: +2, R356: the Full acceptance run asks for every disc in one evening and re-reads the damaged disc overnight. 2026-12-09: 937 -> 951, R297: one Reporting a problem section, copy, attach, send. 2026-12-09: 929 -> 937, R304: REPORT_NEXT_STEP, the one next-step sentence error boxes share. 2026-12-09: +6, Drive setup says what the window does with the offset search (KDD-50). 2026-12-09: +3 for the one-disc Full acceptance run (R324). (G12 to G16, R285 to R289): +15, the Guide says what the screen says: the time-left forms, the three-read default, Naming scheme and Picard integration, the Uninstall window's boxes, and three buttons it never named  # 2026-12-28 (TASKS R457): +15, the guide on the reading-speed check.
    # 311 on arrival (2026-12-09, TASKS R283): About sizes itself from its content, through a view
    # the fit can measure. One job still: the two Help viewers; the measuring view lives in `ui/dialogs/fit_scroll_area.py`.
    # 2026-12-24 (TASKS R426, About writes the home folder as `~`): +10.
    # 382 -> 384 (2026-12-28, TASKS R508: where the app's logs and their copies are, asked of `log_copies` or said in its one place.)
    # 384 -> 383 (2026-12-29 (TASKS R516): -1, About takes no version from the bare Qt package.)
    "ui/help_dialogs.py": 383,  # 2026-12-27 (TASKS R462): +2, About names the problem log.  # 2026-12-14 (merge of 0.7.137's cover and tags work): both, the real count after the merge. 2026-12-14: 314 -> 331, R291: the Guide opens with its contents list and find box (the logic is ui/guide_navigation.py). 2026-12-14 (R348): 344 -> 353, About re-reads its Setup lines while open (`refresh_setup`). 2026-12-14 (R348): 318 -> 344, About's Setup section carries Setup & Updates' status lines. 2026-12-14 (R306): +4, a build's record is a Details line under it. 2026-12-10: +3, why About is 720 px wide.
    # 315 -> 359 (2026-09-06): path_escape_reasons, the ONE decision the
    # Settings validator and the argv chokepoint now share. Placed here because
    # settings_validation already imports naming and the question is about a
    # naming template; a third module for one pure function would be the new
    # file rule #7 refuses.
    # **359 -> 376** (2026-09-25, D18: `%N`/`%M` work everywhere): the preview fills in `%N`/`%M` and writes a typed brace as the parenthesis the file gets.
    # 376 -> 408 on 2026-09-28 (review R4, R5): `render_scheme` renders a cyanrip `{key}` scheme with the look-alike table this module owns, for the overwrite guard's folder; beside `render_preview`, its %-template twin.
    # 408 -> 414 on 2026-09-28: `render_scheme` trims each path component's edges, as cyanrip's `crip_trim_path_components` does.
    # **414 -> 475** (2026-10-26, TASKS R88, the owner's interim): `name_bytes_on_disk` and `NAME_MAX_BYTES`, the byte count of a name as cyanrip writes it, beside the look-alike table it counts with, and `scheme_keys`, beside the pattern `render_scheme` substitutes by.
    # 454 -> 500 (R524: signs typed in a pattern, and what a track code is in a folder)
    "naming.py": 500,  # 2026-12-28 (TASKS R88, cyanrip's own cut of a long name): -10, `render_scheme` hands over to `ripper_path_names.py`, the one renderer.  # 2026-12-24 (TASKS R431, the *Disc template* that no rip read is gone): -11.
    # +29 on 2026-09-04: `is_secure_rerip_verdict` and its reasoning. It is
    # DELIBERATELY here rather than at the worker that calls it — the point of
    # the fix is that the module owning read stability owns the classification,
    # so a consumer cannot form a second opinion about the same sentence.
    # 2759 -> 2819 (2026-09-06): the dispatch fix. `looks_like_cyanrip_log`
    # read exactly the first non-blank line and sent a valid cyanrip log with
    # one line of preamble to the legacy-format parser — zero tracks from
    # fourteen. The growth is the bounded scan, the legacy-format discriminator
    # it needs, the
    # named group the completeness sweep requires, and why each exists. The
    # module is long because it is a line-by-line contract with another
    # project; splitting it is tracked separately and is not this change.
    # **2819 -> 2831 on 2026-09-16 (+12)**: the round-20 rename, accepting BOTH
    # `Frame retries:` and `Retry limit:` permanently, plus the comment saying
    # why both and why in advance — the rename is invisible to the parse and not
    # to the completeness sweep, so the new label has to be here before their
    # build ships. The eleven lines of reasoning are the load-bearing part: a
    # later reader tidying this to a single label breaks every acceptance log
    # already filed under `docs/`.
    # **2831 -> 2937 (2026-09-21).** The both-wordings parser: `_TRACK_START`
    # accepts the fork's §0.3 rename alongside the wording every log written so
    # far carries, and the new `Encoder errors:` footer is parsed rather than
    # ignored. Nearly all of it is the reasoning — why the delimiter is
    # structural (the rename alone takes a real 14-track log to 0 tracks under a
    # report still claiming 14), why taking half of a split claim is worse than
    # taking neither, and why `not applicable` is not a failure. That reasoning is
    # the seam contract in prose, and it is what stops the next reader
    # "simplifying" the old wording away once .14 ships.
    # **2937 -> 2973 (2026-09-24, round 26 lap 4)**: `finished_track` and
    # `partial_summary_denominator` are made public HERE so the rip worker and the
    # report stop keeping their own copies — the copies are what drifted.
    # **2973 -> 2975** (2026-09-24, the sweep that retired the old ripper's name): comments now name the old ripper by its role rather than its name, which reflowed a few lines.
    # +1 on 2026-09-26: the `Accurip 450` comment names both cyanrip wordings, `.16`'s and `.17`'s (round 27 lap 4), so it stays true of both.
    # **2976 -> 3023** (2026-09-26): the one-frame note now says whose number differs — the log keeps its own count, and the note tells a re-read of ours apart from the ripper disagreeing with its own log (the Full run).
    # **3023 -> 3032** (2026-09-27, round 28 lap 3 S12): `Partial files:`, announced for `.18`, joins `_IGNORED_DISC_LINES` with its reason. The table is what the completeness sweep and the generated consumer contract read, so the entry cannot live elsewhere.
    # **3032 -> 3064** (2026-09-28, the round-28 Full run): `secure_rerip_verdict_converged`, the one home of which way a `-Z` verdict went, so the rip worker can grade its diagnostic by it; the parser's own loop now calls it instead of restating the `agreed >= 1` rule.
    # **3064 -> 3189** (2026-09-28, the Full run's F5/F6): `Tracks to rip:` graduates from the ignore list to a line rule, and `interruption_point` classifies the two published `Interrupted at:` shapes. The patterns must live here: the completeness sweep walks this module's own regex constants, and the rule table is what the generated consumer contract publishes.
    # **3189 -> 3233** (2026-09-28, round 29 lap 1 S37-S39: the fork's proposed repeat-limit wording, `Done; (repeat limit of %i reads reached; at most %i reads agreed)`): `_SECURE_DONE_FAIL` reads it beside `no matches found`, before any build prints it (round 20's order). Nearly all of it is the reasoning: why "no matches found" never meant "no two reads agreed" (the round-28 artifact, lines 381-385), and why the new arm matches only the prefix — too strict a pattern fails toward a false "Test and Copy CRC identical".
    # **3233 -> 3345** (2026-10-05, TASKS.md, *Found while integrating*, item 1): `secure_rerip_progress` and `secure_rerip_limit_agreement`. The `Repeating ripping` line graduates from the ignore list to a parsed rule, and the fork's `at most M reads agreed` is read as a fragment, so a limit-hit track carries how many of its reads agreed. They must live here: the completeness sweep walks this module's regex constants and the rule tables are what the consumer contract publishes. Most of the growth is the derivation from cyanrip's source of when a floor is exact.
    # **3345 -> 3399** (2026-10-05, the fork's round 30 lap 9 S11/S12): `.20`'s `Ripping errors: N (including M paranoia skips)`. `_RIP_ERRORS` gains the optional `skips` group and the handler keeps N, M and the `Encoder errors:` failed count as numbers, so the read-speed ladder can subtract the skips. The pattern must live here (the rule table is what the generated contract publishes); most of the growth is the citations saying what N counts and why a suffix we cannot read is not zero skips.
    # **3399 -> 3428** (2026-10-05, found by the structure fuzz test): an
    # implausible `Ripping errors:` count is stored as not determined and never
    # reads as "No errors occurred" (`_plausible_count`, `_MAX_PLAUSIBLE_ERROR_COUNT`).
    # **3428 -> 3431** (2026-10-06): the one-frame tally reads its round-31 label
    # beside the current one (the fork's round 30 lap 11 S16).
    # **3431 -> 3467** (2026-10-06, TASKS *Found while integrating* item 4): twenty-one
    # value patterns rewritten from a lazy capture before `\s*$` (quadratic in a
    # blank run) to a greedy one. The growth is the note above `_DRIVE` saying
    # which two shapes, why, and where the equivalence proof lives, plus ruff
    # wrapping five patterns that grew past 88 columns. The patterns must stay
    # here: the rule tables are what the generated consumer contract publishes.
    # **3467 -> 3472** (2026-10-06, round 30's closing run: a head-only cut of a tool's output, swept): four log records quote a cyanrip value head and tail, counted.
    # **3472 -> 3474** (2026-10-12): the track-1 pregap comment now says the additive
    # EAC arm is inferred from the sectors, not read from an EAC log (fork round 32 lap 3 S10).
    # **3474 -> 3822** (2026-10-14, readiness for the fork's `.23`, upstream rc3): the
    # `AccurateRip ID:` rule, the `AcoustID:` and disc-ID-guard ignore entries, and a
    # data track's block (`is data, skipping:`, its outcome line, its per-sector
    # diagnostics, its `CRC32:` and `Sector EDC:` rows, and the four data statuses).
    # They must live here: the completeness sweep walks this module's regex
    # constants and the rule tables are what the generated consumer contract
    # publishes. Most of the growth is the citations into `cyanrip@aa45b975` that
    # derive each shape, and why a data track's CRC is not an audio CRC.
    # **3822 -> 3854** (2026-10-16, TASKS R20 part 2, round 35): the `Disc ISRC:` line's pattern and handler, beside the other per-track lines.
    # **3854 -> 3869** (2026-10-17, round 35 lap 6): the `Disc ISRC:` line's fourth shape, `<code> (<reason>)`, from `.25`.
    # **3869 -> 3928** (2026-10-19, TASKS R26, round 35): the `Beyond disc:` line's pattern, its listing and its handler, beside `Appended:`, with the citation into `cyanrip@93afa15` that derives the shape.
    # **3928 -> 3941** (2026-10-20, the owner's word "yes, read twice by default"): the disc-level `AccurateRip:` line is parsed, because only it tells a failed lookup from a disc not in the database.
    # **3941 -> 4171** (2026-10-21, round 36 lap 1 S4 to S6, read from the fork's draft at `cyanrip@cef0f629`): `.26`'s three new lines. The `Accurate stream:` and `Recordable:` line and value patterns with every wording cited into `src/drive_caps.c`, the two pure readers `accurate_stream_state` / `recordable_state` with their docstrings, the shared `unrecognised` path, the two-search `Pregap source:` pattern and its pair reader, and the reason the general row's bound went from 64 to 200. They live here because the completeness sweep and the generated contract read this module's patterns and tables.
    # **4171 -> 4176** (2026-10-21, TASKS R13): the four data-track statuses are built from `data_tracks.DATA_TRACK_MARKER`, and say so.
    # **3941 -> 3983** the 2026-10-21 known-fixes item 3: `is_ripper_error_line`, the one predicate the worker and the parser share, and the bounded head-and-tail collection of the ripper's error lines into `RipLog.ripper_error_lines`.
    # **-> 4218** (2026-10-21): the entries above landed together on one branch.
    # **3941 -> 3975** (2026-10-21, TASKS R7, the verified-read chase): `secure_rerip_read_checksum`, the checksum each `-Z` read prints, as a fragment pattern applied only to lines the loop's own patterns claim, and why it may only be compared within one loop.
    # **3975 -> 4022** (2026-10-21, TASKS R7, same day): `secure_rerip_read_checksum`, and the fork's PROPOSED kept-read clause on the limit line (round 36 lap 4 S11, `secure_rerip_limit_kept_read`), read before any build emits it, buffered for the track like the agreement count.
    # **-> 4300** (2026-10-21): the entries above landed together on one branch.
    # **4300 -> 4334** (2026-10-26, the fork's `.27`, round 36 lap 7 S5): the `Kept read began:` pattern with its citations, its listing and its handler beside `Elapsed:`; the instant itself is read by `kept_read.py`, which the `-j` record's reader shares.
    # **4334 -> 4364** (2026-10-26, `.27`, round 36 lap 7 S6): the `not written whole:` pattern and its rule beside `Encoder errors:`, claimed only below that line. The bounding and the report live in `written_whole.py`.
    # **4364 -> 4368** (2026-10-26): the unrecognised `Kept read began:` value is logged head and tail by `diagnostics.bounded_chars`, not cut at the head (`tests/test_dependency_output_is_never_cut_at_the_head.py` caught it).
    # **4368 -> 4408** (2026-10-26, the fork's round 36 lap 8 S26): `read with no error reported.` added to `_TRACK_START` beside `read successfully!`, with why it is not a verification claim, and `read_reported_no_error`, the ONE predicate the five `endswith("successfully!")` sites now ask. It lives beside the pattern whose alternatives it names.
    # **4408 -> 4450** (2026-10-26, `.27`, round 36 lap 8 S21): the `Pregap search:` line pattern with its citations, its listing, its `_TrackAcc` slot and its handler beside `Pregap source:`, which logs a reworded value. The value itself is read by `pregap_search.py`.
    # **4450 -> 4551** (2026-10-26, the fork's round 36 lap 10 S11, TASKS R81): the `time limit` arm of `_SECURE_DONE_FAIL` with why it must read as not converged, the `Re-read limit:` line rule, `secure_rerip_limit_stop` (the claim made here), the buffered and in-block handling, and the listings. Which limit a claimed line names, and the header's seconds, are read in `reread_limit.py`.
    # **4551 -> 4618** (2026-10-26, peer review 2.4, TASKS R86): `_TRACK_ECHO_HEADER`, its listing, `_TrackAcc.echo_reached`, `_is_track_verdict_row`, the latch in the block loop and its counted warning, so a value cyanrip echoes (the disc's CD-TEXT) cannot set a track's verdict. It must sit in the block loop it guards; the citations for the print order are the reason it is safe.
    # **4618 -> 4651** (2026-10-29, round 37 lap 1): the loop's state and dispatch for `.28`'s `Pregap searches:` and `Names shortened:` blocks, their two fields and four contract-table rows, and `Speed:`'s `failed` arm; the reading itself lives in `parsers/cyanrip_disc_blocks.py`.
    # **4651 -> 4732** (2026-11-03, TASKS R86): the disc header's echo guards. Each held row's `echo_latch` and the ONCE rows' `clear` in the rule tables (most of the growth is those entries no longer fitting one line), the five clearers beside the `_LineRule` they serve, one check in `_apply_line_rules`, one call in the loop and the clearing after it. They must sit at the dispatch they guard; the state, the order argument and the logging live in `parsers/cyanrip_echo_guard.py`.
    # **4732 -> 4736** (2026-11-03, TASKS R113): the health line says "1 ripping error", not "1 ripping errors", with the comment that says why.
    # **4736 -> 4790** (2026-11-04, the fork's round 38 lap 1, `.29` proposed): the loop's dispatch, `_TrackAcc` slots and table rows for S5 `Secure re-reads:`, S7 `Filtered:` (refused inside the echo), S8 `Pregap length: A or B frames (undecided)` with the guard that keeps a range from reading as a known LSN, and S9 `Embedded cover art:`; every reading lives in `secure_rereads_footer.py` and `ripper_track_notes.py`.
    # **4790 -> 4796** (2026-11-04, TASKS R128 (c)): `_take_rip_completed` reads its optional `(N of M tracks)` with `present_int_or_none`, two calls reflowed onto three lines each, with the comment that says why. The sweep that found it is `tests/test_optional_groups_are_read_as_optional.py`.
    # **4796 -> 4821** (2026-11-05, the fork's `.30`, round 38 lap 8 S16 and S17, our lap 9 S10): the `track_other_read` rule in the indented table, the echo boundary's refusal of it, and the per-track accumulator and its flush; the reading is `other_reads.py`.
    # **4821 -> 4866** (2026-11-11, round 39, `.31`): `.31`'s `--reread-until-accuraterip` lines: the verdict predicate reads the AccurateRip-matched early end as not converged (unread, the track had no verdict, which the EAC-layout log fills in as convergence), the row's `overruled` phrase, `secure_rerip_ar_overrule` beside `secure_rerip_limit_stop`, and the buffering of the fact with the verdict it describes; the patterns and the dataclass live in `reread_ar_overrule.py`.
    # **4866 -> 4857** (2026-11-12, the fork's round 39 lap 3 S14): the `C2 errors:` reading moved out to `c2_declaration.py`; `_take_c2` now only calls it.
    # **4857 -> 4864** (2026-11-16, TASKS R174, the fork's round 41 lap 1 S16): `_RIP_ERRORS` gains the `parts` group for the wording that names every part of the count, the comment saying why it cannot take `including`'s line, `_Disc.ripping_error_parts`, its hand-over, and the warning that names a part we do not know; `_ripping_error_skips` and every reading moved out to `ripping_error_parts.py`.
    # **4864 -> 4889** (2026-11-16, TASKS R176, the fork's round 38 lap 3 S17): the `disc_mcn` disc rule, held by the ONCE echo guard as `DiscID:` and `CDDB ID:` beside it are, with its handler, its clearer, `_Disc.disc_mcn` and the hand-over; every reading of the value lives in `disc_mcn.py`, shared with the `-I` parser.
    # **4889 -> 4911** (2026-11-23, the fork's round 42 lap 1 S7): `.35`'s `Session gap:` track line, read by its own module (`session_gap.py`) and kept on the track with a warning for an unread wording; the rule, the builder field, the flush and the contract row stay here, beside `Appended:` and `Beyond disc:`, the block's other rows.
    # **4911 -> 4975** (2026-11-25): TASKS R193, `.36`'s readers ahead of the build: the four album rows' `unknown (…)` form, the `Drive speed:` row and its range, each a rule in this file's own tables; the split of this file is R232.
    # **4975 -> 4987** (2026-11-25, TASKS R227: the fork's proposed `Pregap sample peak:` row, read before any build prints it; the reader is `parsers/pregap_peak.py`): the track field, its hand-over, its rule in the track loop and its place in the enumerated track patterns.
    # **4987 -> 5003** (2026-11-26, the owner's relay: 0.7.131 must read `.36`'s `Appended:` in samples): the reason, the unit group, the samples field and its hand-over.
    # **5003 -> 5034** (2026-11-26, the fork's round 43 lap 1 S60: today's `Appended:` counts frames reached, not silence; `Prepended:` was never read): the reason, `_PREPENDED_SILENCE`, `_edge_silence` and the two prepended fields.
    # **5034 -> 5037** (2026-11-26, the fork's round 43 lap 1 S4: the `Drive speed:` row's echo latch in the release before `.36`): the latch and its reason.
    # **5037 -> 5054** (2026-12-03, TASKS R220: the EAC-layout header names the encoder that ran): the `Encoder:` disc rule, held by the ONCE echo guard like `Paranoia level:` beside it, with its handler, clearer, `_Disc.encoder` and hand-over; it leaves the skimmed list, whose entry said it waited for a rendered home. The line it renders is `eac_header_rows.encoder_lines`.
    # **5054 -> 5066** (2026-12-03, TASKS R44): `_START_LSN` keeps its `(with offset: N)` as `read_start_sector`, the read's own first sector an error position is counted from (the fork's round 36 lap 5 S7), with the builder field and its hand-over.
    # **5037 -> 5113** (2026-12-03, our round 44 lap 4 S9: `.37`'s reworded lines read in both forms): both spellings of the per-track AccurateRip rows, `is_ripper_error_line` asking `ripper_line_wordings` first (the new stop notice opens with a fatal prefix), the documented-list rows for the reworded lookup, cover-art and overwrite-refusal lines, and the rules, `_Disc` slots, handlers and hand-over for `Tray lock:`, `Output folder:` and the naming warning. Every reading lives in `ripper_line_wordings.py` and `parsers/cyanrip_run_notes.py`; the rules must sit in this file's tables.
    # **-> 5142** (2026-12-03): the round 44 branches' changes to this module, merged.
    # **5142 -> 5150** (2026-12-09, the fork's round 45 lap 9 S18): `_OFFSET` reads the singular `sample` of an offset of one, with the comment citing the source line that inflects it.
    # **5150 -> 5181** (2026-12-09, the fork's round 45 lap 9 S9): `.38`'s `Pregap re-read:` line, read by `pregap_reread.py`; the track field, its hand-over, its rule in the track loop with the unrecognised-wording warning, and its place in the enumerated track patterns.
    # **5181 -> 5207** (2026-12-09, the fork's round 45 lap 9 S9 and S16): the two-search `Pregap source:` pattern admits `.38`'s raw P-W re-read clause before its counts, with the comment quoting both new forms from the source, and its handler keeps that clause in the provenance.
    # **5207 -> 5233** (2026-12-09, the fork's round 45 lap 9 S10): `.38`'s `Accurate stream measured:` header row, read by `accurate_stream_measured.py`; the disc rule beside `Accurate stream:` with why that anchored pattern never takes it, its handler, `_Disc`'s field and the hand-over.
    # **5393 -> 5402** (2026-12-27, TASKS R456): keeps the header's `Speed:` value as printed; the rule that reads it is `read_speed_lock.py`.
    # 5421 -> 5441 (TASKS R513, R515: what `.42` keeps of a killed rip)
    # 5441 -> 5442 (TASKS R515: `.42`'s last step)
    # 5442 -> 5463 (2026-12-29, TASKS R525: `.42`'s four new forms, read in written_whole.py and cyanrip_final_tags.py)
    # 5463 -> 5500 (2026-12-29 (TASKS R527): `.43`'s lines)
    # 5500 -> 5506 (2026-12-29 (TASKS R527): `.43`'s lines)
    # 5506 -> 5518 (2026-12-29 (TASKS R527): a line cut in the middle is not read)
    # 5518 -> 5527 (TASKS R528: a track the ripper may have moved after a bad spot)
    # 5527 -> 5532 (2026-12-29 (TASKS R528, a doubted track's place is settled only where CTDB has it in line with the disc's other tracks): each surface asks `track_place`.)
    "parsers/cyanrip_log.py": 5532,  # 2026-12-28 (TASKS R506): +5, a row of frame 450 is not a match.  # 2026-12-28 (TASKS R475): +9, `.42`'s `Speed at exit:` row.  # 2026-12-28 (TASKS R473): +5, a long error line keeps its end.  # 2026-12-27 (TASKS R452, the fork's `.41`): +3, the two-search source line admits a stretch, `LSN A to B`.  # 2026-12-26 (TASKS R439): +17, the five lines of a disc that leaves mid-rip, read by `media_change.py`: its rules, its one handler, the field and the hand-over.  # 2026-12-25 (TASKS R435): +1, why two values ask for their last character.  # 2026-12-23: +30, `.40`'s `Lock at exit:` row, its `Pregap re-reads:` block with its state and dispatch, their two pattern-table rows, and the one-bit form of the two-search source (round 47 lap 1 S5 to S7); the readers are in `parsers/cyanrip_run_notes.py`, `parsers/cyanrip_disc_blocks.py` and `pregap_reread.py`.  # 2026-12-21 (TASKS R405): -5, the unclaimed-line tally moved to `parsers/cyanrip_unclaimed.py` and carried on the RipLog.  # 2026-12-16 (R372, the fork's round 46 lap 3 S5 to S7): +86, `.39` rebuilt's stop on request: the `Done;` arm with the comment quoting both forms from the source, `last whole read` in the kept clause, the row's phrase, and `Track N not read whole` (its pattern with the source it cites, its reader `track_not_read_whole`, the loop's handling, `_Disc`'s field and the section entry); and `Partial files:`'s comment corrected, since `.39` prints it beside `Rip completed: yes`.  # 2026-12-16: +28, `.39`'s `Read libraries:` claimed below `Encoder:` (its regex with the source it cites, the rule, handler and clearer) for the EAC-layout `Used interface` row (R372).
    # +29 (2026-09-05): `secure_rerip_tracks_scoped`, the ONE predicate that
    # `rig_check` and the acceptance script's `expect-secure-rerip` both read.
    # It belongs beside the dataclass it interrogates; a third module for one
    # pure function would be the new-file-as-last-resort rule broken to satisfy
    # a line count.
    # **883 -> 884** (2026-09-24): Accurip 450 is ONE frame, not a pressing. The `accuraterip_offset` comment corrected.
    # **884 -> 889** (2026-09-24, the sweep that retired the old ripper's name): comments now name the old ripper by its role rather than its name, which reflowed a few lines.
    # +1 on 2026-09-26: the `Accurip 450` comment names both cyanrip wordings, `.16`'s and `.17`'s (round 27 lap 4), so it stays true of both.
    # **890 -> 896** (2026-09-26): `partially_accurate_logged`, the log's own one-frame count beside the ripper's tally (the Full run).
    # **896 -> 904** (2026-09-28, the Full run's F5): `tracks_to_rip` and `tracks_to_rip_numbers`, the ripper's own statement of which tracks it was told to extract.
    # **904 -> 905** (2026-09-28, round 29 lap 1 S37-S39: the fork's proposed repeat-limit wording, `Done; (repeat limit of %i reads reached; at most %i reads agreed)`): the `secure_rerip_converged` comment names both wordings and no longer says a hit limit means no two reads agreed.
    # **905 -> 945** (2026-10-05, TASKS.md, *Found while integrating*, item 1): `RereadAgreement` and `TrackResult.secure_rerip_agreement`, the count of agreeing reads beside the verdict it belongs to, with what makes it exact or a floor. It belongs beside the dataclass it extends.
    # **945 -> 982** (2026-10-05, the fork's round 30 lap 9 S11/S12): `ripping_errors`, `ripping_errors_paranoia_skips`, `encoder_failed_tracks` and the `drive_read_errors` property, beside the dataclass's other footer fields, with the citations for what cyanrip's count holds.
    # **982 -> 987** (2026-10-06, the lead-in sweep's finding, TASKS *Found while integrating* item 4): `_FIELD`'s value read
    # greedily, `(?:\S(?:.*\S)?)?` for a lazy `.*?`, with the note saying why.
    # **987 -> 1015** (2026-10-14, the fork's `.23`): `TrackResult.data_crc32` and
    # `data_sector_edc`, a data track's own facts, kept out of `copy_crc` on
    # purpose, and `RipLog.accuraterip_disc_id`, each beside the dataclass it fills.
    # **1015 -> 1022** (2026-10-16, TASKS R20 part 2, round 35): three `TrackResult` fields for the `Disc ISRC:` line.
    # **1022 -> 1023** (2026-10-17, round 35 lap 6): the `not_used` state named in the field's comment.
    # **1023 -> 1032** (2026-10-19, TASKS R26, round 35): two `TrackResult` fields for the `Beyond disc:` line.
    # **1032 -> 1037** (2026-10-20, the owner's word "yes, read twice by default"): the `accuraterip_disc_status` field the parser fills.
    # **1037 -> 1138** (2026-10-21, round 36 lap 1 S4 to S6): the state constants for `.26`'s two drive-header lines (with why `not_present` and `unrecognised` exist), the four `RippingInfo` fields, and `TrackResult.pregap_search_frames` with why None is not "the searches agreed".
    # **1037 -> 1044** `RipLog.ripper_error_lines` and `ripper_error_lines_total` (2026-10-21, known-fixes item 3), the parsed fields `rip_health` compares with the summary.
    # **1037 -> 1062** (2026-10-21, TASKS R7): `LimitKeptRead` and `TrackResult.secure_rerip_kept_read`, and the fork's PROPOSED kept-read clause on the limit line (round 36 lap 4 S11, `secure_rerip_limit_kept_read`), read before any build emits it.
    # **-> 1170** (2026-10-21): the entries above landed together on one branch.
    # **1170 -> 1179** (2026-10-26, `.27`, round 36 lap 7 S5): `TrackResult.kept_read_began` and its state, with why "" is not "no read".
    # **1179 -> 1187** (2026-10-26, `.27`, round 36 lap 7 S6): `RipLog.not_written_whole` and its total, beside the other footer fields.
    # **1187 -> 1195** (2026-10-26, `.27`, round 36 lap 8 S21): `TrackResult.pregap_search`, with why None is never "no search" or "a clean search".
    # **1195 -> 1209** (2026-10-26, the fork's round 36 lap 10 S11, TASKS R81): `TrackResult.secure_rerip_limit_stop` and `RippingInfo.reread_time_limit_*`; the dataclass and states live in `reread_limit.py`.
    # **1209 -> 1214** (2026-10-29, round 37 lap 1): `RippingInfo.pregap_searches` and `names_shortened`, with the import of their type.
    # **1214 -> 1222** (2026-11-03, TASKS R114, a first pass a securing read replaced keeps its own -Z verdict): `TrackResult.first_pass_reread` with its comment, and `track_read_effort_flag` asking `first_pass_reread.did_not_converge`; the dataclass and the reading live in that module.
    # **1222 -> 1237** (2026-11-04, the fork's round 38 lap 1, `.29` proposed): `RipLog.secure_rereads` and the three per-track fields, `pregap_undecided_frames`, `filtered`, `ripper_cover_art`, with their imports.
    # **1237 -> 1245** (2026-11-05, the fork's `.30`, round 38 lap 8 S16 and S17, our lap 9 S10): `TrackResult.other_reads` and its count, with what an empty one does not mean.
    # **1245 -> 1251** (2026-11-11, round 39, `.31`): `TrackResult.secure_rerip_ar_overrule`, `.31`'s overruled agreement, beside the four -Z fields it describes the same reads as.
    # **1251 -> 1258** (2026-11-12, the fork's round 39 lap 3 S14): `RippingInfo.c2_declared` and its reason, what the `C2 errors:` line says the capabilities page declares, beside `c2_pointers` whose comment now says "not used", never "the drive doesn't support it"; the reader is `c2_declaration.py`.
    # **1258 -> 1270** (2026-11-16, TASKS R156, the fork's round 40 lap 3 S14): `TrackResult.kept_read_pass`, which pass's read the file holds, beside `first_pass_reread`, the other fact the merge writes, with what each value means.
    # **1270 -> 1275** (2026-11-16, TASKS R174, the fork's round 41 lap 1 S16): `RipLog.ripping_error_parts`, every part of the `Ripping errors:` count named, with its import and what None and `unknown` mean.
    # **1275 -> 1281** (2026-11-16, TASKS R176, the fork's round 38 lap 3 S17): `RipLog.disc_mcn`, the `Disc MCN:` row as a state, with its import and what it is (a pressing's identity, not a TOC fact).
    # 1281 -> 1288 (2026-11-23): `TrackResult.session_gap`, `.35`'s CD-Extra cut made by assumption, with its comment; the dataclass lives in `session_gap.py`.
    # **1288 -> 1322** (2026-11-25): R193: `RipLog.album_loudness_unknown` and the three `drive_speed_*` fields, documented; and `drive_read_errors` takes `.36`'s named parts that no drive read caused out of the count the read-speed ladder steps on.
    # **1322 -> 1327** (2026-11-25, TASKS R227: the fork's proposed `Pregap sample peak:` row, read before any build prints it; the reader is `parsers/pregap_peak.py`): `TrackResult.pregap_peak` and its comment.
    # **1327 -> 1329** (2026-11-26, the owner's relay: 0.7.131 must read `.36`'s `Appended:` in samples): `TrackResult.appended_silence_samples`.
    # **1329 -> 1333** (2026-11-26, the fork's round 43 lap 1 S60: today's `Appended:` counts frames reached, not silence; `Prepended:` was never read): the two prepended fields and the samples field's meaning.
    # 1333 -> 1337 (2026-12-03, TASKS R220): `RippingInfo.encoder`, cyanrip's `Encoder:` row, with the comment saying what it names.
    # 1337 -> 1342 (2026-12-03, TASKS R44): `TrackResult.read_start_sector`, with the comment saying what it is counted from.
    # **1333 -> 1341** (2026-12-03, our round 44 lap 4 S9: `.37`'s reworded lines read in both forms): `RipLog.output_folders`, `tray_lock` and `naming_scheme_warnings`, read by `parsers/cyanrip_run_notes.py`.
    # **-> 1353** (2026-12-03): the round 44 branches' changes to this module, merged.
    # **1399 -> 1402** (2026-12-27, TASKS R456): the `speed_line` field and what it means.
    # 1404 -> 1407 (TASKS R513, R515: what `.42` keeps of a killed rip)
    # 1407 -> 1408 (TASKS R515: `.42`'s last step)
    # 1408 -> 1414 (TASKS R448, a track rebuilt from its reads)
    # 1414 -> 1416 (2026-12-29, TASKS R525: `.42`'s four new forms, read in written_whole.py and cyanrip_final_tags.py)
    # 1416 -> 1422 (2026-12-29 (TASKS R527): `.43`'s lines)
    # 1422 -> 1425 (TASKS R528: a track the ripper may have moved after a bad spot)
    "parsers/rip_log.py": 1425,  # 2026-12-28 (TASKS R475): +2, `RipLog.speed_at_exit`.  # 2026-12-26 (TASKS R439): +3, `RipLog.media_change`.  # 2026-12-23: +9, `RipLog.lock_at_exit` and `RippingInfo.pregap_rereads` with what each names (round 47 lap 1 S5 and S7).  # 2026-12-21 (TASKS R405): +5, `RipLog.unrecognised_lines` and `unrecognised_lines_total` with what they carry; the tally is `parsers/cyanrip_unclaimed.py`.  # 2026-12-16 (R372): +5, `RipLog.tracks_not_read_whole` with what it names.  # 2026-12-16: +5, `RippingInfo.read_libraries` with what it names (R372).  # earlier +52: uniform_reread_baseline + the measured comment explaining why a fixed 3-pass floor cannot discriminate under -Z N (all 14 tracks flagged on a clean disc, 2026-09-22),; +3 2026-12-03: RippingInfo.defeat_audio_cache_source, the cache row's probe and time (R163); +7 2026-12-09 (the fork's round 45 lap 9 S9): `TrackResult.pregap_reread`, the `.38` re-read, read by `pregap_reread.py`; +3 2026-12-09: the `.38` re-read form of the two-search line, in `pregap_search_frames`' comment; +9 2026-12-09: `RippingInfo.accurate_stream_measured`, `.38`'s measured accurate stream (round 45 lap 9 S10)
    # **903 -> 904 (2026-09-23)**: the read-offset hint names the real wizard path.
    # **904 -> 887** (2026-09-24, the sweep that retired the old ripper's name): down: the old ripper's config reader, kill pattern or reference line was removed.
    # **887 -> 928 (2026-09-24)**: the `Container owner` check, which names the
    # app or terminal the container belongs to. The lookup is in
    # `container_scope.py`; only the CheckResult mapping lives here, beside the
    # other checks, because a check that lived elsewhere would need to import
    # this module back.
    # **928 -> 957 (2026-09-28)**: `check_dependencies` passes the GUI's own deadline and names the tools a stopped check did not reach; it is the CheckResult mapping, which lives with the other checks.
    # **957 -> 961** (2026-10-06, round 30's closing run: a head-only cut of a tool's output, swept): the wrapper-answer snippet a user is shown keeps head and tail, counted.
    # **961 -> 1000** (2026-11-13, each drive rips at its own read offset, the owner's rule of 2026-11-12): `--doctor`'s read-offset check lists every saved drive's offset through `offset_config.offset_for_drive` instead of echoing one global value.
    "preflight.py": 1030,  # 2026-12-16, TASKS R352: 1006 -> 1030, `check_lrclib`, LRCLIB's row among the network checks, asked only with Settings' Lyrics on (the opt-in reaches --doctor) and through the adapter's `probe`, and the docstring line saying so. 2026-12-14 (R348): 1004 -> 1006, the setup hint names Settings → Run setup again…, and ruff format wraps the shorter line in brackets. +4 2026-12-03: --doctor emits the drive report and shows its detail when OK (R137)
    # **367 -> 370** (2026-09-24): Accurip 450 is ONE frame, not a pressing. Two docstrings stated the old mechanism as fact.
    # **370 -> 373** (2026-09-28, the Full run's track 3): the retried-track copy carries `replaced_because`.
    # **370 -> 410** (2026-09-28, `-Z` that `-r` cannot satisfy): `recovery_secure_rerip_ceiling`, which caps the ladder's own fallback `-Z` (`MAX_SECURE_REREP`, defined here) at what the user's `-r` lets converge. Beside the bound it caps, and shared by the ladder and the auto-fix so they cannot disagree.
    # **410 -> 414** (2026-09-28, the `-Z` wording): the ladder's reason strings name N+1 identical passes for `-Z N`, and two comments say so.
    # **414 -> 415** (2026-09-28, same): `unstable_tracks`' docstring stops saying a track that hit the limit had no two reads agree.
    # **418 -> 450** (2026-10-05, the fork's `+platterpus.20`): `_instability_explains_arm`, which keeps a paranoia skip and a `-Z` track at the repeat limit, both `with errors` from `.20`, out of the whole-disc step-down. It is the trigger's own exclusion, so it sits beside `read_errors_present`; most of the growth is the docstring saying why, and that the policy question is the maintainer's.
    # **450 -> 465** (2026-10-05, the fork's round 30 lap 9 S12): `read_errors_present` reads `RipLog.drive_read_errors` first, so `.20`'s paranoia skips leave the whole-disc step-down, and the module docstring says a step also needs the pass to have finished. The decision itself went to a new focused module, `ladder_trigger.py`, rather than here.
    # **465 -> 467** (2026-10-19, TASKS D2, `disallow_any_generics` retired): the retried-track copy carries `trigger` again (schema v36); it had been dropped since v0.6.19.
    # **467 -> 470** (2026-10-21, TASKS R13): the retry list asks `data_tracks.is_data_track`.
    # **467 -> 472** (2026-10-21, TASKS R7, the verified-read chase): the retried-track copy carries `kept_read` and a copy of `verified_read_chase` (schema 39); both are derived and copied by `verified_read_chase.py`.
    # **-> 475** (2026-10-21): the entries above landed together on one branch.
    # **475 -> 479** (2026-10-26, run B): the retried-track copy carries `pass_unfinished` and `not_replaced_because` (schema 40).
    # **479 -> 497** (2026-12-27, TASKS R456): each pass's measured speed and the lock's reason in the report block; the rule itself is `read_speed_lock.py`.
    "read_speed_ladder.py": 517,  # 2026-12-28 (TASKS R457): +1, the same in the module's docstring.  # 2026-12-28 (TASKS R480): +19, `slowest_taken`, the one place the slowest speed a drive took is worked out.
    # **667 -> 673 on 2026-09-15**: `ArtifactEntry.missing`, so "the file is not
    # there" stops being something a reader has to infer from errno text.
    # **673 -> 690** (2026-09-24): `AlbumLoudnessCoverage`, report schema v26, what the album loudness rows were measured over.
    # **690 -> 712** (2026-09-24, #36): `ComponentInventory`, the one inventory type, and v27's `dependencies_measured_at`.
    # **712 -> 723** (2026-09-25, D14: control characters in the tag-only fields are replaced, and the report says so): `TagFixEntry` and `DiscBlock.tag_control_characters_replaced`.
    # **723 -> 727** (2026-09-25, D16, KDD-38: metadata may not forge a log signature): `DiscBlock.eac_log_signature_lines_defused`.
    # **727 -> 730** (2026-09-28, the Full run's track 3): `RetriedTrackBlock.replaced_because`, schema v30.
    # **730 -> 733** (2026-10-05): `realtime_multiplier_basis` says the multiplier is always elapsed over the audio read, and when the key is absent.
    # **733 -> 747** (2026-10-05, round 30 lap 4 S43): `ComponentEntry`, `COMPONENTS.json`'s row with `version_text` beside `version`. A type beside `ComponentInventory`, the type it is a field of; its own type so the rip report's `DependencyEntry` does not change.
    # **747 -> 754** (2026-10-06, ruling C1, KDD-41): `OutcomeBlock` names `securing_pass_started` / `securing_pass_exit_code` and says `ripper_exit_code` is the album pass's (schema v31), beside the field it splits.
    # **754 -> 772** (2026-10-06, W6): `RipperRecordBlock`, schema v32's `outcome.ripper_record` (cyanrip's own `-j` record of the album pass), beside `OutcomeBlock`, the block it is a field of.
    # **772 -> 761** (2026-10-07, the inert Re-compress FLACs setting removed on the maintainer's ruling): lowered: `RecompressBlock` and the three re-compress keys (schema v33).
    # **761 -> 768** (2026-10-14, schema v34): `RipBlock.accuraterip_disc_id` and
    # `TrackBlock.data_crc32` / `data_sector_edc`, the fork's `.23` facts, each in
    # the TypedDict it types.
    # **761 -> 768** (2026-10-14, TASKS R9): `OutcomeBlock.securing_pass_record`, schema v34, with the comment saying what each state means; its block type lives in `record_fate.py`.
    # **-> 775** (2026-10-14, integration): the two v34 changes above combined in one unreleased version.
    # **775 -> 782** (2026-10-14, integration): three branches raised this separately on the same base; merged, the module carries all of their changes, so the number is the sum of the growths each recorded above.
    # **782 -> 788** (2026-10-16, TASKS R20 part 2, round 35): the three per-track `disc_isrc` keys.
    # **788 -> 795** (2026-10-19, TASKS D2, `disallow_any_generics` retired): `RetriedTrackBlock.trigger` (schema v36) and `EtaSampleBlock.pass_kind`, keys the worker always wrote, each in the TypedDict it types.
    # **795 -> 800** (2026-10-19, TASKS R26, round 35): the two per-track `beyond_disc` keys.
    # **800 -> 807** (2026-10-20, the owner's word "yes, read twice by default"): `verdict.basis` and `secure_rerip.accuraterip_standing`, report schema 39.
    # **807 -> 815** (2026-10-20, round 35, the fork's exit classes from release 36): `OutcomeBlock.ripper_exit_class` and `ripper_exit_build_tag`, schema 39 additions; the vocabulary is `ripper_exit_class.ExitClass`.
    # **815 -> 825** (2026-10-21, round 36 lap 1 S4 to S6): `RipBlock.accurate_stream` / `recordable` and their reasons, and `TrackBlock.pregap_search_frames`, schema 39 (unreleased, additions only).
    # **825 -> 837** (2026-10-21, a derived MP3's ReplayGain is measured on the MP3): `Mp3ReplayGainBlock` and `TranscodeBlock.replaygain`, the report shape beside the other blocks.
    # **825 -> 871** (2026-10-21, TASKS R44): `ErrorPositionEntry`, `TrackErrorPositionsBlock`, `ErrorPositionsBlock` and `DiscBlock.error_positions`, schema 39 (unreleased, additions only).
    # **-> 883** (2026-10-21): both of the above landed together, the MP3 ReplayGain block and R44's error positions.
    # **815 -> 819** (2026-10-21, TASKS P2 #6): `RipBlock.read_offset_check`, typed by `read_offset_check.ReadOffsetCheckBlock`.
    # **-> 887** (2026-10-21): the entries above landed together on one branch.
    # **815 -> 855** (2026-10-21, TASKS R7, the verified-read chase): `ChaseAttemptBlock`, `VerifiedReadChaseBlock`, and the two retried-track keys and the `verified_rereads` key that carry them, each with what it means.
    # **855 -> 869** (2026-10-21, TASKS R7, same day): `KeptReadBlock` and the per-track `secure_rerip_kept_read` key, and the fork's PROPOSED kept-read clause on the limit line (round 36 lap 4 S11, `secure_rerip_limit_kept_read`), read before any build emits it.
    # **-> 941** (2026-10-21): the entries above landed together on one branch.
    # **815 -> 835** (2026-10-21, TASKS R43): per-track CTDB results. The new logic lives in its own modules (`ctdb/sweep.py`, `ctdb/matching.py`, `ctdb/track_wording.py`); this file only carries the result to its readers.
    # **-> 961** (2026-10-21): the entries above landed together on one branch.
    # **835 -> 838** (2026-10-21, TASKS R43): the whole-disc offset sweep: a match names its offset and a no-match the range tried; the sweep itself is in `ctdb/sweep.py` and the matching in `ctdb/matching.py`.
    # **-> 964** (2026-10-21): the entries above landed together on one branch.
    # **815 -> 835** (2026-10-21, TASKS P2 #5): `VerificationCompletenessBlock` and the `completeness.verification` key that carries it.
    # **-> 984** (2026-10-21): the entries above landed together on one branch.
    # **984 -> 989** (2026-10-26, `.27`, round 36 lap 7 S5): `TrackBlock.kept_read_began` and `kept_read_began_state`, schema 40.
    # **989 -> 993** (2026-10-26, TASKS R48, `/11`): `TrackErrorPositionsBlock.kept_read_began` and its state, schema 40.
    # **993 -> 998** (2026-10-26, `.27`, round 36 lap 7 S6): `RipBlock.not_written_whole` and `not_written_whole_not_kept`, schema 40.
    # **984 -> 994** (2026-10-26, run B): `RetriedTrackBlock.pass_unfinished` and `not_replaced_because` (schema 40), in the one place the report's shape is declared.
    # **994 -> 997** (2026-10-26, run C of the 0.7.112 Full runs): `DerivedBlock.timed_out_waiting_for_transcode` (schema 40).
    # **-> 1011** (2026-10-26): the entries above landed together on one branch.
    # **+R43** (2026-10-26, TASKS R43, the CTDB localisation): schema v40's three blocks (`CtdbDifferenceBlock`, `CtdbLocalisationEntryBlock`, `CtdbLocalisationBlock`) and the two fields that hold them; every report block is declared here.
    # **-> 1045** (2026-10-26): merged with the session branch; the entries above landed together.
    # **984 -> 987** (2026-10-26, the owner's EAC-parity plan of record, row 8): `TrackBlock.accuraterip_contradiction` (v40), declared where the report's shape is declared.
    # **987 -> 996** (2026-10-26, plan of record row 9): `TrackProofBlock` and `TrackBlock.proof` (v40).
    # **-> 1023** (2026-10-26): the entries above landed together on one branch.
    # **-> 1057** (2026-10-26): the entries above landed together on one branch.
    # **1011 -> 1017** (2026-10-26, `.27`, round 36 lap 8 S21): `TrackBlock.pregap_search`, schema 40; its block type lives in `pregap_search.py`.
    # **-> 1063** (2026-10-26): the entries above landed together on one branch.
    # **1063 -> 1084** (2026-10-26, the fork's round 36 lap 10 S11, TASKS R81): `LimitStopBlock`, `TrackBlock.secure_rerip_limit_stop` and `RipBlock.reread_time_limit_*`, schema 41.
    # **1084 -> 1088** (2026-11-03, TASKS R64): `OutcomeBlock.securing_pass_exit_codes` (schema v42) and its import.
    # **1088 -> 1091** (2026-11-03, TASKS R62, who cancelled a rip): `OutcomeBlock.cancelled_by` (schema v42) and its import.
    # **1084 -> 1087** (2026-11-03, TASKS R59 (b), run C of 2026-10-22): the health of the reads the album keeps, when every counted error was in a read the album replaced. The placement lives in `replaced_read_errors.py`; only the plumbing is here: `ripper_health_status`, the ripper's own sentence beside `health_status`.
    # **1094 -> 1110** (2026-11-03, TASKS R114, a first pass a securing read replaced keeps its own -Z verdict): `FirstPassRereadBlock` and `TrackBlock.first_pass_reread` (schema v42).
    # **1110 -> 1139** (2026-11-03, TASKS R117, records that reached no reader): `PregapSearchesEntry`, `NameShortenedEntry`, `EarlierDiagnosticsBlock` and their keys on `RipBlock` and `DiagnosticsBlock` (schema v42).
    # **1094 -> 1096** (2026-11-03, review B4): `OutcomeBlock.securing_pass_paranoia_counts`, the securing pass's own disc paranoia block (the album's `paranoia_counts` left that run out).
    # **1094 -> 1096** (2026-11-03, review C4): `TranscodeBlock.encoder_argv`, beside the block it types.
    # **1143 -> 1167** (2026-11-04, the fork's round 38 lap 1, `.29` proposed): schema 43's typed fields: `rip.secure_rereads`, per track `pregap_undecided_frames` / `filtered` / `ripper_cover_art`, and the error-positions row's `block_crcs`.
    # **1167 -> 1216** (2026-11-04, TASKS R43, the CTDB repair): schema 44's `ctdb.repair` typed as three blocks (the record, a rewritten track, a corrected word), beside the CTDB blocks they extend.
    # **1216 -> 1237** (2026-11-05, TASKS R133, the automatic CTDB repair): `CtdbAfterRepairBlock` and `settings.ctdb_repair_after_rip` (schema 44, unreleased).
    # **1237 -> 1277** (2026-11-05, the fork's `.30`, round 38 lap 8 S16 and S17, our lap 9 S10): `DistinctReadEntry`, the row's four `distinct_reads` keys, `TrackBlock.other_reads` and `DiscBlock.drive_declared`.
    # **1277 -> 1292** (2026-11-11, round 39's G3, the record): `TrackRecordBlock` and `TrackBlock.record` (schema 45), beside the track block it types.
    # **1292 -> 1328** (2026-11-11, round 39 G1): schema 45's chase fields on `VerifiedReadChaseBlock` and `ChaseAttemptBlock`, each commented where its shape is declared; the rules are `chase_budget.py`.
    # **1328 -> 1351** (2026-11-11, round 39's G2, TASKS R138): `AccurateRipDatabaseAnswerBlock`, `AccurateRipLookupBlock` and their keys on the repair's blocks, beside the blocks they extend.
    # **1351 -> 1355** (2026-11-12, the fork's round 39 lap 3 S14): `RipBlock.c2_declared` and `c2_declared_reason` (schema 46), beside `c2_pointers`.
    # **1355 -> 1359** (2026-11-16, TASKS R176, the fork's round 38 lap 3 S17): `RipBlock.disc_mcn` (schema 47), beside the disc IDs; its block type lives in `disc_mcn.py`.
    # **1359 -> 1363** (2026-11-25, TASKS R227: the fork's proposed `Pregap sample peak:` row, read before any build prints it; the reader is `parsers/pregap_peak.py`): the track block's `pregap_peak` key, typed.
    # **1363 -> 1365** (2026-11-26, the owner's relay: 0.7.131 must read `.36`'s `Appended:` in samples): the report's `appended_silence_samples`, typed.
    # **1365 -> 1368** (2026-11-26, the fork's round 43 lap 1 S60: today's `Appended:` counts frames reached, not silence; `Prepended:` was never read): the prepended keys, typed.
    # **1368 -> 1379** (2026-12-03, TASKS R160, the whole `-j` record in the report): `RipBlock.encode_failures`, the track block's `encode_failures` and `RipReport.ripper_diagnostics` (schema 49), typed; the block types live in `record_embed.py` and `record_encode_failures.py`.
    # **1379 -> 1383** (2026-12-03, TASKS R192): the track block's `session_gap` (schema 49), typed; its block type lives in `session_gap.py`.
    # **1368 -> 1374** (2026-12-03, TASKS R131): the error-positions row's v49 `reread_by_later_pass` and `kept_read`, with their meaning.
    # **1368 -> 1371** (2026-12-03, our round 44 lap 4 S9: `.37`'s reworded lines read in both forms): the error-positions row inherits `failed_reads_report.TrackDriveReadsFields`, which defines the v49 keys.
    # **1368 -> 1371** (2026-12-03, TASKS R201-R203): `RipReport.derived_extras`; the block's own types are in `derived_extras_blocks.py`.
    # **-> 1395** (2026-12-03): the round 44 branches' changes to this module, merged.
    # **-> 1392** (2026-12-03): the round 44 branches' changes to this module, merged.
    # **1392 -> 1396** (2026-12-03, R223): `RipBlock.tray_lock`, typed by `tray_lock_report.TrayLockBlock`.
    # **-> 1399** (2026-12-03): `r44-sends` merged with the integration branch (R223 and R201-R203 both grew it).
    # **1399 -> 1401** (2026-12-03, R206, round 44): `DiscBlock.tags_from_cd_text` (v49): an unknown rip's tags from the disc's CD-TEXT, said in the report.
    # **1401 -> 1404** (2026-12-05, TASKS R207): `DiscBlock.release_found_by` (v50), how the release was found.
    # **1404 -> 1409** (2026-12-09, the fork's round 45 lap 9 S9): `.38`'s `Pregap re-read:` line, read by `pregap_reread.py`; the per-track `pregap_reread` block's field.
    # **1409 -> 1413** (2026-12-09, the fork's round 45 lap 9 S10): `.38`'s `Accurate stream measured:` header row, read by `accurate_stream_measured.py`; its field beside `accurate_stream`.
    # **1563 -> 1574** (2026-12-27, TASKS R456): schema 61's four fields.
    # **1616 -> 1647** (2026-12-28, TASKS R468): `RepairCheckBlock` and its track rows, declared where every block of the report is.
    # 1650 -> 1654 (TASKS R513, R515: what `.42` keeps of a killed rip)
    # 1654 -> 1686 (TASKS R448, a track rebuilt from its reads)
    # 1686 -> 1690 (2026-12-29 (TASKS R527): `.43`'s lines)
    # 1690 -> 1693 (TASKS R528: a track the ripper may have moved after a bad spot)
    # 1693 -> 1699 (2026-12-29 (TASKS R528, a doubted track's place is settled only where CTDB has it in line with the disc's other tracks): each surface asks `track_place`.)
    "report_types.py": 1699,  # 2026-12-28 (TASKS R480): +1, when `slowed_down` is null.  # 2026-12-28 (TASKS R475): +2, `rip.speed_at_exit`.  # 2026-12-27 (TASKS R459): +42, schema v61's `AccurateRipSubmissionBlock` with its disc and track rows, declared where the report's shape is.  # 2026-12-26 (TASKS R439): +4, schema v60's `rip.media_change`.  # 2026-12-24 (TASKS R425): +6, schema v59: `tries`, `failed_tries`, `additional_failed`, and `embed_resized`, which was written and not declared.  # 2026-12-23: +16, schema v58: `lock_at_exit`, `PregapRereadsEntry`, `pregap_rereads` and `disc.ripper_system` (round 47 lap 1 S5 to S8).  # 2026-12-21 (TASKS R405, schema v57): +3, `LogParseBlock`'s two keys for the lines no rule read; their builder is `unrecognised_output.py`.  # 2026-12-19 (TASKS R334, schema v56): +4, `RipReport.kept_tracks` and its import; the block's type lives in `kept_tracks.py`.  # 2026-12-16 (R49, R372, schema v55): +47, the stop's fields on the rip and limit blocks, `ReadTimeEntry` and `StoppedReadEntry`, and the `/17` fields on the read and track rows, each with what it carries.  # TASKS R43 (2026-12-16): +25, schema v54's `CtdbSubmissionBlock` and its refusal rows, `CtdbBlock.submission` (NotRequired: added after the block is built) and `SettingsBlock.ctdb_submit_after_rip`, declared where the report's shape is. TASKS R49 (2026-12-16): +5, `TrackBlock.unreadable_on_this_drive` declared, its shape in `unreadable_words.py`. TASKS R44 (2026-12-16): +11, schema v53's `counts_from`, `sectors_listed` and `securing_pass`, declared where the block is. +29 2026-12-14 (TASKS R254): `kernel_link`, schema v52, declared beside the rip report's other blocks with its line shape (`KernelLinkBlock`).
    # **761 -> 769** (2026-10-14, TASKS P1 #1, the disc ripped against the disc looked up): `DiscBlock.lookup_disc_id` and `identity_check` (v34), each with its provenance, in the one place the report's shape is declared.
    # +23 on 2026-09-04: two SKIPs promoted to FAIL, with the reasoning that
    # separates them from the SKIP one branch up. "Nothing was given to look
    # at" and "a folder was given and holds no log" are different facts, and
    # the comment is what stops the next reader collapsing them again — §G is
    # ARCHIVAL and this exit code is its whole grade.
    # +3 (2026-09-05): now DELEGATES the "was the re-read exercised?" count
    # instead of computing it inline, so the manifest row and the graded verb
    # cannot answer one question with two keys.
    # **899 -> 940 (2026-09-24, the 0.6.55 acceptance bundle)**: a FAILED rip's empty parse
    # names the failure (`_rip_failure`) instead of calling it unexplained; it reads
    # the same report as `_rip_was_cancelled`, so it belongs beside it.
    # **940 -> 976** (2026-09-24): the paranoia row reads `READ` (the fork's 3.02x, not our 2.87x) and grades the bound per counter, which a sum could hide.
    # 976 -> 979 on 2026-09-25: errors="replace" on two probe pipes, and the argv
    # builder reached through composition.build_cyanrip_backend, not built here.
    # **979 -> 998** (2026-09-29, the round-29 Full run): `pin_line` names the build under
    # review and its round, where a fixed sentence said a test pin was expected.
    # **998 -> 1009** (landed 2026-09-29, written 2026-09-28 as `167e0d4c`): the reference argv's `-r`/`-Z` come from `Config()` instead of a hand-typed `-r 3 -Z 3`, a pair that can never converge and that the argv chokepoint now refuses; the comment says so.
    # **1009 -> 1012** (2026-10-06, ruling C1): `_rip_failure` phrases each pass's exit through `rip_pass_exit.PassExits`, the one phrasing every reader shares; the phrasing itself lives there.
    # **1012 -> 1018** (2026-10-13, round 32 lap 5 S11): `DIAGNOSTICS_FLAG` is imported from `diagnostics_record` rather than spelled here, with the reason (two copies could strip one spelling and append the other); the cache-probe row names `--cache-probe`.
    # **1018 -> 1020** (2026-10-27, external review item 3.3): `encoding="utf-8"` on each text-mode subprocess pipe, so the child's bytes are decoded as UTF-8 under any locale; one keyword per call, swept by `tests/test_inbound_text.py`.
    # **1020 -> 942** (2026-11-03, review B4): the paranoia row moved to `paranoia_scope.py` and now reads the securing pass's own log too; what stays is finding that log beside the album's.
    # 951 -> 953 (2026-12-29, R533: the banner line, not the first line)
    "rig_check.py": 953,  # 2026-12-28 (TASKS R165): +8, the check is told which rip it grades, and names it.  # 2026-12-28 (TASKS R473): +1, a failed probe's words keep their end.
    # **493 -> 496** (2026-09-24): Accurip 450 is ONE frame, not a pressing. The label is kept (a real sidecar holds it); the comment says so.
    # **496 -> 506** (2026-09-26): the one-frame row is relabelled "frame 450", not "+450", which read as an offset; its two labels are named constants, and the column widened to fit.
    # **506 -> 511** (2026-09-30): `with_addendum` takes the addendum a caller already holds (`extra`), so the self-audit joins a report's embedded addendum through the one join.
    # **511 -> 532** (2026-10-05): `securing_pass_log_path_for`, the sidecar the securing pass's own ripper log is kept in, beside the addendum's, with why it is `.txt` and never `.log`.
    # **532 -> 536** (2026-10-19): an unrecorded re-read reason renders as not recorded, not as instability (TASKS D2).
    # **536 -> 562** (2026-11-03, TASKS R112, review A1/A2/B1 of that day's Full run: one verdict for a track AccurateRip contradicts, on every surface): `SupersededTrack.contradiction`, and a reproduced read AccurateRip contradicts is never called CONFIRMED; the row is `track_proof.contradicted_tracks_sentence`.
    # **562 -> 593** (2026-11-11, round 39 G1): `merged_rows` and `TRIGGER_MIXED`, so a rip that swaps twice (Archival Exact's securing pass, then its album-pass chase) keeps both swaps' rows in its one sidecar.
    # **593 -> 595** (2026-11-16, TASKS R88): the name of a file we write beside one cyanrip named is now built through `sibling_names`, the one place the before-Start name-length check reads its margin from: its two suffixes are re-exported from there, with the reason.
    # **595 -> 614** (2026-11-25, TASKS R226, the fork's PP-14: the addendum carries a time): `SupersededTrack.read_began`, the `Written:` line and its reason, the `Read began:` row, the stamp in `write_addendum`, and the rebuild's read start.
    # 604 -> 606 (2026-12-29 (TASKS R527): a line cut in the middle is not read)
    "rip_addendum.py": 606,
    # **1216 -> 1287** (2026-09-25): `_grade_a_reported_completion`, round 21 §C. The
    # completion check graded OK off the boolean; it now reads the ripper's own
    # counts and error tally. It is a check of this registry, so it lives here.
    # **1287 -> 1301** (2026-09-26, the maintainer's quick run): the completion check compares the ripper's count with the tracks ASKED for (`completeness.tracks_expected`), not the disc total, so a deliberate partial rip is not graded as contradicting itself.
    # 1301 -> 1322 on 2026-09-26: `_ar_matched` reads the confidence through
    # `accuraterip_is_match` instead of the result's words, with the docstring saying why.
    # **1322 -> 1464 on 2026-09-28** (the Full run's F6): the audio-file check names every file the ripper's log does not account for (`_audio_accounting`, `_report_unaccounted`) instead of counting a cancelled rip's partial read into "all with content" at OK, and `_rip_did_not_finish` is the one "finished?" predicate both of its findings use. They sit beside the check they serve, in the registry module every check lives in; most of the growth is the docstrings saying what each grade means.
    # **1464 -> 1542** (2026-09-30): the `eac_log_agreement` check (the EAC-style log's CRCs against the ripper's own log, a second caller of `parity.compare_logs`) and `run_checks` recording which findings each check produced, so the acceptance grader reads the audit's attribution instead of re-running it.
    # **1542 -> 1550** (2026-09-30): `eac_log_agreement` applies the auto-fix addendum before comparing (round 27's re-read track 3 read as a disagreement without it).
    # **1550 -> 1562** (2026-10-05, `parity-baseline-is-ours`): `parity.ParityReport.ok` now refuses a baseline that is one of our own EAC-layout exports, and `eac_log_agreement` says so, naming the line, instead of falling through to a "DISAGREE" no track showed. It is a branch of the check it serves.
    # **1562 -> 1577** (2026-10-06, ruling C1): a failed rip's notes say which pass each exit code describes, add the securing pass's when it ran, and label the command as the securing pass's when it was the last run. The phrasing lives in `rip_pass_exit.py`.
    # **1577 -> 1582** (2026-10-06, the maintainer's narrowing of the acceptance grader): `OPEN_ROUND_WARNING`, the open-round warning's opening named once so the acceptance grader recognises it by the same words.
    # **1582 -> 1590 (2026-10-07, round 31 lap 1 E7)**: the handshake-note audit
    # delegates to `handshake_note`, keys on the released arm, and says when a
    # released build was cut while a round was open.
    # **1590 -> 1613** (2026-10-14, TASKS P1 #1, the disc ripped against the disc looked up): `_audit_disc_identity` asks whether the disc ripped is the disc looked up, of the same predicate the report used, on the report's own fields. The comparison itself lives in `disc_identity.py`.
    # **1613 -> 1628** (2026-10-26, run C of the 0.7.112 Full runs, section N): the completion grade scopes the ripping-error warning to the reads the album keeps. The attribution is `rip_health.errors_in_replaced_reads`; only the grade's wording is here.
    # **1628 -> 1641** (2026-10-26, runs A and D): `cue_integrity` hands `validate_cue` the disc's ISRCs from the report when the first-pass argv carried `--prefer-disc-isrc`; the judging is `cue_validate.py`.
    # **1641 -> 1654** (2026-10-26, `.27`, round 36 lap 8 S21): an unknown pre-gap's finding names what the sub-channel search saw, the counts that tell CRC failures from misplaced frames. The sentence is `pregap_search.describe`.
    # **1654 -> 1667** (2026-11-03, TASKS R112): the completion grade withholds its OK when the report records a track AccurateRip contradicts, worded by `track_proof.contradicted_tracks_sentence`.
    # **1667 -> 1684** (2026-11-03, TASKS R112, review A1/A2/B1 of that day's Full run: one verdict for a track AccurateRip contradicts, on every surface): the completion grade reads the report's per-track contradiction, recognises the `health_status` sentence `rip_health.contradicted_health` writes, and keeps the clean word out of its OK.
    # **1684 -> 1702** (2026-11-04, TASKS R122): `cue_integrity` hands `cue_emphasis.check_flags_pre` every pass's argv and each track's `pre_emphasis`, so a pre-emphasised track kept with `-W` whose cue lacks FLAGS PRE warns. The rule is `cue_emphasis.py`.
    # **1702 -> 1710** (2026-11-16, TASKS R59 (a), the owner's word "4. a"): `RIPPING_ERRORS_WARNING` and `ripping_errors_warning`, the completion check's tally warning named once, so the acceptance grader that may expect it compares the whole sentence the audit wrote. The rule for when it is expected is `uiscript/expected_warnings.py`.
    # **1710 -> 1713** (2026-11-26, the fork's round 43 lap 1 S52: the audit says the build was not declared released, not that it came from an open round): the reason, cited, beside the sentence.
    # **1713 -> 1723** (2026-12-09, the fork's round 45 lap 9 S9): `.38`'s `Pregap re-read:` line, read by `pregap_reread.py`; the unknown pre-gap finding names what the re-read came to.
    # 1746 -> 1801 (TASKS R513, R515: what `.42` keeps of a killed rip)
    "rip_audit.py": 1801,  # TASKS R359 (2026-12-16): +23, an unknown-disc rip has no disc of a set to identify, so the medium check reaches ok by the report's own unknown mode, and warns when that mode still names a release.
    # **1404 -> 1405** (2026-09-24): Accurip 450 is ONE frame, not a pressing. `_describe_status` says 'a match on one frame only'.
    # **1405 -> 1412** (2026-10-19, TASKS D2, `disallow_any_generics` retired): both track readers accept a list or nothing, so `"tracks": 5` no longer makes `best_of_plan` raise; found by typing the report `dict[str, object]`.
    "rip_compare.py": 1412,
    # **422 -> 437** (2026-09-28, the 2026-09-28 Full run's five 2-of-14 rips that said "not in CTDB"): `RipFileSet.rip_log`, the parsed log that named the files, so the CTDB verify reads the disc's track count from the SAME record that scoped the files rather than a second parse that could pick another log. The helper that walks the logs returns it beside the names; the count itself lives in `ctdb/coverage.py`.
    # **437 -> 439** (2026-12-05, TASKS R217: the audio suffixes a rip can leave gain `.aiff`, `.opus` and `.ogg`)
    "rip_files.py": 451,  # 2026-12-23 (TASKS R411, a part-read file is not said to be another rip's): +12.
    # **2302 -> 2402 on 2026-09-15**: `SUPERSEDED_GATE`, `OPTIONAL_ARTIFACTS`, and
    # the gate-vs-result check in `_issues`. It is the block that decides whether
    # this report tells the truth about what was verified, and the 2026-09-15 run
    # is why: five of eight rips said `"ran"` over a null result. The added lines
    # are mostly the account of how the existing guard could not fire — which is
    # the part a future reader has to have before they "simplify" it back.
    # +14: the two verification-issue codes promoted to named constants so the
    # acceptance verb can grade on them instead of copying the vocabulary,
    # **2416 -> 2430 (2026-09-24)**: schema v25, `settings.every_setting`. The key
    # sits in the settings builder it extends and the history paragraph sits above
    # `REPORT_SCHEMA_VERSION` with every other version's — the file's own rule is
    # that a schema change is explained where the number lives. The derivation is
    # in `user_settings.py`, so this is one call, not a list.
    # **2430 -> 2462 (2026-09-24, the 0.6.55 acceptance bundle)**: `RIP_DID_NOT_FINISH_GATE` and
    # `UNFINISHED_RIP_STATUSES` — a gate on a rip that never finished no longer
    # says "ran"; the vocabulary lives beside `SUPERSEDED_GATE`, its sibling.
    # **2462 -> 2479 (2026-09-24, round 26 lap 4)**: the offset-variant sentence uses the
    # parser's denominator rule, and a rip that never finished is not called read-unstable.
    # **2479 -> 2490** (2026-09-24): schema v26 `album_loudness_covers` plus its history note.
    # **2490 -> 2494** (2026-09-24, #36): schema v27's history note.
    # **2494 -> 2495** (2026-09-24, the sweep that retired the old ripper's name): comments now name the old ripper by its role rather than its name, which reflowed a few lines.
    # **2495 -> 2515** (2026-09-25, D14: control characters in the tag-only fields are replaced, and the report says so): schema v28 and the `tag_control_characters_replaced` issue.
    # **2515 -> 2528** (2026-09-25, D16, KDD-38: metadata may not forge a log signature): schema v29 and the `eac_log_signature_line_defused` issue.
    # **2528 -> 2546** (2026-09-26, the maintainer's quick run): a missing EAC-layout log is healthy when the rip's own settings turned it off (`_setting_was_on`).
    # **2546 -> 2554** (2026-09-26): the report passes the log's own count to the one-frame note, so our re-read is not described as the ripper disagreeing (the Full run).
    # **2554 -> 2581** (2026-09-26, the fork's S16): a rip whose log records no track is no longer blamed on the pressing, the database or the offset, and only a log that parsed whole can say so.
    # **2581 -> 2587** (2026-09-28, the Full run's track 3): the schema v30 note, beside the version it describes.
    # **2587 -> 2609** (2026-09-28, the 2026-09-28 Full run's five 2-of-14 rips that said "not in CTDB"): `NOT_WHOLE_DISC_GATE` beside its sibling gate states, and the one place `_build` corrects `gates.ctdb` from the verdict, where the settings-derived gate and the result meet. The verdict's value is imported from `ctdb/coverage.py`, so the builder stays adapter-free.
    # **2609 -> 2667** (2026-09-28, the round-28 Full run: a debug block marked truncated, tail-only, uncounted, under a scope saying "since launch"): `_debug_scope`, the scope sentence built from what the lines ARE — the buffer's counted drop with its span, and this report's own elision — and `build_debug_log` taking the count. The sentence describes the report's block, so it lives with the block.
    # **2581 -> 2582** (2026-09-28, the `-Z` wording): the `secure_rerip_converged` comment says a hit repeat limit can follow two reads that agreed, which "without any two agreeing" denied.
    # **2668 -> 2683** (2026-10-05, the 2026-10-04 run's section I report): `build_gates` takes the launched-check ledger, so a cancelled rip whose checks began says "superseded" or "ran" rather than "not run", and applies "superseded" first; the docstring says why a cancel can start the chain.
    # **2683 -> 2705** (2026-10-06, ruling C1, KDD-41): schema v31 — `build_outcome` writes the securing pass's exit apart from the album pass's, the issue wording names the album pass, and the v31 history note sits beside the version. The keys are `rip_pass_exit.py`'s.
    # **2705 -> 2731** (2026-10-06, W6): schema v32 — `build_outcome` takes cyanrip's own record and writes `ripper_record` (built by `ripper_ending.report_block`, because this is the one place holding the status, our exit code and the record), the `ripper_record_disagrees` issue, and the v32 note.
    # **2731 -> 2735** (2026-10-07): the defused-lines issue names both shapes it now covers, and the v29 note says the field widened without a schema bump.
    # **2735 -> 2677** (2026-10-07, the inert Re-compress FLACs setting removed on the maintainer's ruling): lowered: schema v33 — the re-compress serializer, gate, settings key and two issue rows went, and the v33 note sits beside the version.
    # **2677 -> 2696** (2026-10-14, schema v34): the disc's AccurateRip ID and a
    # data track's CRC32 / sector-EDC verdict serialized, with the v34 note beside
    # the version as every bump's is.
    # **2677 -> 2701** (2026-10-14, TASKS R9): schema v34 — the history note, `build_outcome` writing `securing_pass_record` and the `securing_pass_record_missing` issue. Both delegate to `record_fate.py` (`outcome_block`, `missing_issue`); what stays is the one place that builds the outcome block and the one list of issues.
    # **-> 2721** (2026-10-14, integration): both v34 changes above landed in one unreleased schema version; the combined module is the sum of the two, with one v34 note.
    # **2721 -> 2764** (2026-10-14, integration): three branches raised this separately on the same base; merged, the module carries all of their changes, so the number is the sum of the growths each recorded above.
    # **2764 -> 2783** (2026-10-16, TASKS R20): schema v35 — the history note and the loop raising `isrc_disc_differs` / `isrc_disc_malformed` from `disc.isrc_provenance`. Reading the record, comparing and wording live in `isrc_provenance.py`; this is the one place that assembles `issues`.
    # **2783 -> 2796** (2026-10-16, TASKS R20 part 2, round 35): the schema note and the three per-track keys.
    # **2796 -> 2804** (2026-10-19, TASKS D2, `disallow_any_generics` retired): schema v36's history note (`retried_tracks[].trigger` restored) and the `SecureReripBlock` import for the three `secure_rerip` parameters.
    # **2804 -> 2850** (2026-10-19, TASKS R26, round 35): schema v37 — the history note, the two per-track keys, the track blocks built once so `issues` and `tracks` read the same list, and the `beyond_disc_frames_refused` info issue.
    # **2850 -> 2866** (2026-10-19, P1 of the claude-code-skills audit check): schema v38 — the history note and three `ctdb` keys giving the weight behind a match (`best_confidence`, `total_confidence`, `outvoted`).
    # **2866 -> 2889** (2026-10-20, the owner's word "yes, read twice by default"): `verdict.basis` and the schema-39 history note.
    # **2889 -> 2911** (2026-10-20, round 35, the fork's exit classes from release 36): `build_outcome` records `ripper_exit_class` and the tag it was read against, and the schema-39 note says so; the classification lives in `ripper_exit_class.py`.
    # **2911 -> 2991** (2026-10-21, round 36 lap 1 S4 to S6): schema 39's note for `.26`'s three lines, the four `rip` keys, the per-track `pregap_search_frames` with its pair check, and the `recordable_disc` and `pregap_searches_disagree` info issues, in the one place that assembles `issues`.
    # **2991 -> 3004** (2026-10-21, a derived MP3's ReplayGain is measured on the MP3): `transcode.replaygain` in `_transcode` with its v39 history entry, beside the block it extends.
    # **2991 -> 3023** (2026-10-21, TASKS R44): schema 39's note for `disc.error_positions`, and the loop raising `error_positions_reported` (warning) and `error_positions_count_disagrees` (info). Reading and wording live in `error_positions.py`; this is the one place that assembles `issues`.
    # **-> 3036** (2026-10-21): both of the above landed together, the MP3 ReplayGain block and R44's error positions.
    # **2911 -> 2947** (2026-10-21, TASKS P2 #6, the owner's known-fixes item 11): `rip.read_offset_check`, the `offset_lookup` parameter threaded through `build_report`/`_build`/`write_report`, the offset issue and the schema-39 note. The check and its wording live in `read_offset_check.py`.
    # **-> 3072** (2026-10-21): the entries above landed together on one branch.
    # **2911 -> 2935** the 2026-10-21 known-fixes items 3 and 12: the v39 history note, the `health_findings` parameter and the loop that adds them to `issues`, and `health_status` read through `rip_health.effective_health_status`. The findings themselves are worded in `rip_health.py`.
    # **-> 3096** (2026-10-21): the entries above landed together on one branch.
    # **2911 -> 2922** (2026-10-21, TASKS R7, the verified-read chase): the schema-39 note for `kept_read`, `verified_read_chase` and `verified_rereads`.
    # **2922 -> 2950** (2026-10-21, TASKS R7, same day): `_kept_read_block` and the per-track key, and the fork's PROPOSED kept-read clause on the limit line (round 36 lap 4 S11, `secure_rerip_limit_kept_read`), read before any build emits it.
    # **-> 3135** (2026-10-21): the entries above landed together on one branch.
    # **2911 -> 2948** (2026-10-21, TASKS R43): per-track CTDB results. The new logic lives in its own modules (`ctdb/sweep.py`, `ctdb/matching.py`, `ctdb/track_wording.py`); this file only carries the result to its readers.
    # **-> 3172** (2026-10-21): the entries above landed together on one branch.
    # **2948 -> 2968** (2026-10-21, TASKS R43): the whole-disc offset sweep: a match names its offset and a no-match the range tried; the sweep itself is in `ctdb/sweep.py` and the matching in `ctdb/matching.py`.
    # **-> 3192** (2026-10-21): the entries above landed together on one branch.
    # **2911 -> 3009** (2026-10-21, the owner's known-fixes list item 5, TASKS P2 #4/#5): the schema-39 note that `gates.*` narrows, `build_gates` taking the cut-short ledger, `_build` correcting the gates from the results and writing `completeness.verification`, and the `verification_cut_short` issue. The rules and wording live in `verification_gates.py`; this is the one place the report is assembled.
    # **-> 3290** (2026-10-21): the entries above landed together on one branch.
    # **3290 -> 3307** (2026-10-26, `.27`, round 36 lap 7 S5): the schema-40 note and the two per-track `kept_read_began` keys. The reading lives in `kept_read.py`.
    # **3307 -> 3315** (2026-10-26, TASKS R48, `/11`): the schema-40 note for the record's two keys; the reading is `record_track_v11.py`.
    # **3315 -> 3332** (2026-10-26, `.27`, round 36 lap 7 S6): the schema-40 note, the two `rip` keys and the warnings added beside `health_findings`; the wording lives in `written_whole.py`.
    # **3290 -> 3299** (2026-10-26, run B): the schema-40 history note beside `REPORT_SCHEMA_VERSION`.
    # **3299 -> 3307** (2026-10-26, run C): the derived block carries `timed_out_waiting_for_transcode`, and its schema-40 note.
    # **-> 3349** (2026-10-26): the entries above landed together on one branch.
    # **+R43** (2026-10-26, TASKS R43, the CTDB localisation): the v40 history entry and the two serializers for `ctdb.localisation` and `ctdb.tracks[].differences`. They must be dict literals in this file: `tests/test_report_types_completeness.py` reads the report's keys from here.
    # **-> 3401** (2026-10-26): merged with the session branch; the entries above landed together.
    # **3290 -> 3303** (2026-10-26, the owner's EAC-parity plan of record, row 8): the v40 schema note and the per-track `accuraterip_contradiction` field. The rule is `verdict.track_accuraterip_contradiction`; this is the one place the report is assembled.
    # **3303 -> 3330** (2026-10-26, plan of record row 9): the per-track `proof` block and its v40 note; `_build` hands each track the chase list and CTDB's per-track rows, which only the report holds. The decision and wording are `track_proof.py`.
    # **3330 -> 3335** (2026-10-26, plan of record Appendix I defect 3): the v40 note that a re-read track's speed, time and paranoia counters are the shipped read's; the merge itself is in `ui/main_window_rip.py`.
    # **-> 3394** (2026-10-26): the entries above landed together on one branch.
    # **-> 3446** (2026-10-26): the entries above landed together on one branch.
    # **3349 -> 3364** (2026-10-26, `.27`, round 36 lap 8 S21): the schema-40 note and the per-track `pregap_search` key. The reading lives in `pregap_search.py`.
    # **-> 3461** (2026-10-26): the entries above landed together on one branch.
    # **3461 -> 3509** (2026-10-26, the fork's round 36 lap 10 S11, TASKS R81): the schema-41 note, `_limit_stop_block`, and the per-track and `rip` keys.
    # **3509 -> 3516** (2026-10-26, the fork's round 36 lap 10 S12, TASKS R82): the schema-41 note for `disc image` and `disc_read_meaning`.
    # **3516 -> 3539** (2026-11-03, TASKS R64 and R66): the schema-42 history note and `build_outcome`'s `securing_pass_exit_codes`; the pair is built by `securing_exit.py`.
    # **3539 -> 3560** (2026-11-03, TASKS R62, who cancelled a rip): the schema-42 note for `outcome.cancelled_by`, `build_outcome`'s parameter and docstring, and the `rip_cancelled` issue naming who; the words are `cancel_cause.py`'s.
    # **3516 -> 3538** (2026-11-03, TASKS R59 (b), run C of 2026-10-22): the health of the reads the album keeps, when every counted error was in a read the album replaced. The placement lives in `replaced_read_errors.py`; only the plumbing is here: the v42 note, `health_status` asked with the placement, and `ripper_health_status`.
    # **3583 -> 3621** (2026-11-03, TASKS R114, a first pass a securing read replaced keeps its own -Z verdict): the schema-42 note, `_first_pass_block` beside `_limit_stop_block` and `_kept_read_block` it reuses, the per-track key, and the `heavy_reread` message naming what replaced the pass. They must be dict literals in this file (`tests/test_report_types_completeness.py`); the sentences are `first_pass_reread.sentences`.
    # **3621 -> 3669** (2026-11-03, TASKS R117, records that reached no reader): the schema-42 note, `rip.pregap_searches` and `rip.names_shortened` with their two builders beside the other block builders (the `rip` keys must be literals here, `tests/test_report_types_completeness.py`), and `diagnostics` handed to `diagnostics_scope.scoped_to_rip`, where the scoping lives.
    # **3583 -> 3592** (2026-11-03, review B4): `outcome.securing_pass_paranoia_counts` with its v42 schema note; the coercion is `paranoia_scope.counts_block`.
    # **3583 -> 3590** (2026-11-03, review C4): `verification.transcode.encoder_argv` serialised, and its line in the schema history (v42, additions only).
    # **3685 -> 3732** (2026-11-04, the fork's round 38 lap 1, `.29` proposed): schema 43's history note and the keys and issue calls that place `.29`'s readings; the blocks are built in their own modules.
    # **3732 -> 3809** (2026-11-04, TASKS R43, the CTDB repair): schema 44's history note and `_ctdb_repair`, the serializer for `ctdb.repair` beside the other CTDB serializers (a dict literal here, so `tests/test_report_types_completeness.py` can read it). The repair is `ctdb/repair*.py`.
    # **3809 -> 3856** (2026-11-05, TASKS R133, the automatic CTDB repair): `ctdb.after_repair`, selected from `_ctdb` itself, and its schema note.
    # **3856 -> 3881** (2026-11-05, the fork's `.30`, round 38 lap 8 S16 and S17, our lap 9 S10): schema 44's note for the three `.30` readings and the per-track `other_reads` key; the blocks are built in `other_reads.py`, `record_reads.py` and `record_drive_declared.py`.
    # **3881 -> 3930** (2026-11-11, round 39's G3, the record): per track `record` (schema 45) built beside `proof` from the same rip-wide facts, the v45 history note, and the schema bump.
    # **3930 -> 3947** (2026-11-11, round 39 G1): the chase's fields in schema 45's history note beside `REPORT_SCHEMA_VERSION`, the file's own rule; no code here changed.
    # **3947 -> 3987** (2026-11-11, round 39's G2, TASKS R138): `ctdb.repair`'s AccurateRip answers per track and its `accuraterip_lookup`, with their two serializers beside `_ctdb_repair` (dict literals here, so `tests/test_report_types_completeness.py` can read them) and the schema-45 note. The lookup and the answers are `adapters/accuraterip_db.py`, `accuraterip_db_answer.py` and `ctdb/repair_accuraterip.py`.
    # **3987 -> 3988** (2026-11-11): the schema note names `.31`'s new footer state, beside the v45 notes
    # **3988 -> 4000** (2026-11-12, the fork's round 39 lap 3 S14): the schema-46 history note beside `REPORT_SCHEMA_VERSION`, the file's own rule, and `rip.c2_declared` with its reason beside `c2_pointers`; the reader is `c2_declaration.py`.
    # **4000 -> 4026** (2026-11-13, each drive rips at its own read offset, the owner's rule of 2026-11-12): `build_settings` takes the rip's DRIVE's configured offset (`read_offset_configured`), since `Config.read_offset` no longer decides a rip's offset.
    # **4026 -> 4027** (2026-11-16, TASKS R88): the name of a file we write beside one cyanrip named is now built through `sibling_names`, the one place the before-Start name-length check reads its margin from: one import.
    # **4027 -> 4040** (2026-11-16, TASKS R176, the fork's round 38 lap 3 S17): the schema-47 history note beside `REPORT_SCHEMA_VERSION`, the file's own rule, its import, and `rip.disc_mcn` beside the disc IDs; the block is built in `disc_mcn.py`.
    # **4040 -> 4052** (2026-11-25, TASKS R227: the fork's proposed `Pregap sample peak:` row, read before any build prints it; the reader is `parsers/pregap_peak.py`): schema 48's history entry and the track key.
    # **4052 -> 4056** (2026-11-26, the owner's relay: 0.7.131 must read `.36`'s `Appended:` in samples): the key and its line in v48's history.
    # **4056 -> 4059** (2026-11-26, the fork's round 43 lap 1 S60: today's `Appended:` counts frames reached, not silence; `Prepended:` was never read): the prepended keys.
    # **4059 -> 4144** (2026-12-03, TASKS R160, the whole `-j` record in the report): schema 49's history note, the `ripper_diagnostics` argument through `build_report`, `_build` and `write_report`, the top-level key among the bulk blocks, `rip.encode_failures` and the per-track key (dict literals here, `tests/test_report_types_completeness.py`), and the two issues in the one list of issues; reading and wording are `record_embed.py` and `record_encode_failures.py`.
    # **4144 -> 4169** (2026-12-03, TASKS R192): the per-track `session_gap` key beside `end_sector` (a dict literal here, `tests/test_report_types_completeness.py`), the `track_end_assumed` issue in the one list of issues, and v49's note; the wording is `session_gap.py`.
    # **4059 -> 4066** (2026-12-03, TASKS R131): v49's history note and the version.
    # **4059 -> 4083** (2026-12-03, our round 44 lap 4 S9: `.37`'s reworded lines read in both forms): schema v49's documentation and the `drive_failed_reads_reported` issue beside paranoia's positions; the wording is `failed_reads_report.py`'s.
    # **4059 -> 4099** (2026-12-03, TASKS R201-R203): `derived_extras` (schema 49): its history entry, the parameter through `build_report`, `_build` and `write_report`, and `_derived_extras`.
    # **-> 4240** (2026-12-03): the round 44 branches' changes to this module, merged.
    # **-> 4200** (2026-12-03): the round 44 branches' changes to this module, merged.
    # **4200 -> 4217** (2026-12-03, R223, our round 44 lap 4 S10): schema v49's note for `rip.tray_lock`, the block in `_rip_block` and the `tray_lock_not_held` info issue; the block and its words live in `tray_lock_report.py`.
    # **-> 4257** (2026-12-03): `r44-sends` merged with the integration branch (R223 and R201-R203 both grew it).
    # **4257 -> 4259** (2026-12-03, R206, round 44): schema v49's note for `disc.tags_from_cd_text`: an unknown rip's tags from the disc's CD-TEXT, said in the report.
    # **4259 -> 4264** (2026-12-05, TASKS R207): schema v50's note for `disc.release_found_by`.
    # **4259 -> 4266** (2026-12-05, TASKS R210): `cover_art.embed_resized` (v50, additions only) and its schema note.
    # Merged 2026-12-07 (r45-quickwins with main): both branches grew it; the real count after the merge.
    # **4264 -> 4283** (merged 2026-12-07: TASKS R216 and R218's v50 notes and the extra formats' findings, under R207's one v50)
    # **4283 -> 4287** (2026-12-07, TASKS R217: schema 50's note for the copies' `replaygain` `container` and `tag_set`)
    # Merged 2026-12-07 on r45-batch (r45-resetup, r45-quickwins and r45-outputs on round 44's close): the real count after the merge, 4283 -> 4313.
    # **4589 -> 4597** (2026-12-27, TASKS R456): schema 61's history entry and `rip.speed_line`.
    # **4611 -> 4618** (2026-12-28, TASKS R468): the v61 note names the new outcome and `repair_check`.
    # 4628 -> 4646 (TASKS R513, R515: what `.42` keeps of a killed rip)
    # 4646 -> 4653 (TASKS R448, a track rebuilt from its reads)
    # 4661 -> 4663 (2026-12-29, TASKS R525: `.42`'s four new forms, read in written_whole.py and cyanrip_final_tags.py)
    # 4663 -> 4684 (2026-12-29 (TASKS R527): `.43`'s lines)
    # 4684 -> 4686 (2026-12-29 (TASKS R527): `.43`'s lines)
    # 4686 -> 4713 (TASKS R528: a track the ripper may have moved after a bad spot)
    # 4713 -> 4732 (2026-12-29 (TASKS R528, a doubted track's place is settled only where CTDB has it in line with the disc's other tracks): each surface asks `track_place`.)
    "rip_report.py": 4732,  # 2026-12-28 (TASKS R165): +2, the note on `ui_script.section_results`.  # 2026-12-28 (TASKS R475): +10, `rip.speed_at_exit`, its note and its history entry.  # 2026-12-28 (TASKS R472): +4, the v61 note names the two new refusal codes.  # 2026-12-28 (TASKS R473): +4, the v61 note says an attached text over the limit keeps both ends.  # 2026-12-27 (TASKS R459): +6 from 4597, schema v61's note for `accuraterip_submission`, its import and the one call; the block is built in `accuraterip_submission.py`.  # 2026-12-27 (TASKS R452, the fork's `.41`): +6, schema v60's note names what `.41` adds to it.  # 2026-12-26 (TASKS R439): +16, schema v60's note, `rip.media_change` and its warning.  # 2026-12-26 (TASKS R437): +4, no word about a lookup from a record that does not say what was sent.  # 2026-12-24: +7, a stored goal label the settings have left is logged once a launch and at info level, with why (`_stale_rip_goal`).  # 2026-12-24 (TASKS R425): +25, schema v59's history note, the three `cover_art` fields and the issue for back-cover and booklet requests that failed.  # 2026-12-23: +42, schema v58's history note, `rip.lock_at_exit`, `rip.pregap_rereads` and the lock's info issue (round 47 lap 1 S5 to S8); the blocks are built in `tray_lock_report.py`, `pregap_reread.py` and `record_system.py`.  # 2026-12-21 (TASKS R405, KDD-53): +12, schema v57's history note, the import, and `_log_parse` carrying the lines no rule read in every form; the fields are built in `unrecognised_output.py`.  # 2026-12-19 (TASKS R334, D13 A): +25, schema v56's history note, the `kept_tracks` key and its import; the block is built in `kept_tracks.py`.  # 2026-12-16 (R49, R372): +16, schema v55's history note, `rip.tracks_not_read_whole`, and the limit block's request fields.  # TASKS R43 (2026-12-16): +17, schema v54's history note, the settings block's `ctdb_submit_after_rip`, and the one call that adds `ctdb.submission` (built in `ctdb/submission_record.py`). TASKS R49 (2026-12-16): +34, schema v53's note for `tracks[].unreadable_on_this_drive`, the one call that decides it for every track, the field and its issue; the decision and words are `unreadable_track.py` and `unreadable_words.py`. TASKS R44 (2026-12-16): +15, schema v53's history note, the file's own rule; the fields are built in `error_positions.py`. R254 (2026-12-14): +21, schema v52's history note, the file's own rule, and `kernel_link` threaded through `build_report`, `_build` and `write_report` (the block is built in `kernel_link.py`). Merged 2026-12-07 with TASKS R310 (the drive review): the real count after the merge; +16 2026-12-09 (the fork's round 45 lap 9 S9): schema v51's history note and the per-track `pregap_reread` block, built in `pregap_reread.py`; +18 2026-12-09: schema v51's note for `rip.accurate_stream_measured` and its block (round 45 lap 9 S10) (+2 with the import wrapped by ruff format)  # 2026-12-28 (TASKS R457): +6, schema 61's note on `settings.drive_setup.speed_check`.
    # **2677 -> 2720** (2026-10-14, TASKS P1 #1, the disc ripped against the disc looked up): the v34 schema note, the comparison written into `disc` before `issues` reads it, the downgraded verdict kept apart from the AR level `issues` reads, and the two issue codes. The comparison lives in `disc_identity.py`.
    # +68 on 2026-09-04: round 15 split their P5 into P5 (121) and P5a (7,
    # "strings this document does NOT classify"). The addition is the two
    # decision lists — RETAINED_BEYOND_P5 gained five rows and P5A_NOT_RETAINED
    # is new — and almost all of it is the REASON each row went where it did.
    # P5a is explicitly not a safety claim ("two of the rows really are
    # failures" and they do not say which two), so a row without its reasoning
    # beside it is a row the next reader will move on a guess. This module is
    # the provenance record for that seam; splitting the reasons out of it
    # would leave the claim here and the evidence elsewhere.
    # 1051 -> 1090 at round 16. GENERATED DATA, and now genuinely generated:
    # `scripts/emit_ripper_inventory.py` rebuilds the MESSAGES block and the
    # test fixture from the fork's published contract in one parse. The file
    # has said "do not hand-edit, regenerate" since it was written and there was
    # no tool to regenerate it with, which is how it sat at round 6's row count
    # for five rounds. The growth is three more published rows plus the reasons
    # for the rows we retain past P5 — a line count is not a cohesion signal for
    # a table.
    # **1081 -> 1086** (2026-09-28, round 29 lap 1 S37-S39: the fork's proposed repeat-limit wording, `Done; (repeat limit of %i reads reached; at most %i reads agreed)`): a comment at the retained repeat-limit row saying why the new wording gets no row until a contract of theirs publishes it, and why it is graded right without one.
    # **1086 -> 1137** (2026-09-30, round 30 lap 1): regenerated from `.19`'s
    # contract (P5 120 -> 123 rows, each row six lines), plus two retained rows with
    # their reasons: the MusicBrainz message `.18` dropped, and `.19`'s reworded
    # repeat-limit line, which is in P5a beside the old one.
    # **1137 -> 1172** (2026-10-05): regenerated from `.20`'s contract (their round
    # 30 lap 9; P5 123 -> 126 rows, four `-Z` spool errors in, one out), and the
    # retained `Error in encoding: %s` with its reason (`.19` and older print it).
    # **1172 -> 1184** (2026-10-06): regenerated from `.20`'s contract as of their
    # round 30 lap 11 (P5 126 -> 128: the two lines that end a failed `-f` search).
    # **1184 -> 1202** (2026-10-12): `.22`'s contract adds one P5a row, the third
    # repeat-limit wording (`last read %08X, not kept`), retained with its reason
    # beside its two siblings, as `RETAINED_BEYOND_P5`'s invariant requires.
    # **1202 -> 1256** (2026-10-15): regenerated from `.23`'s contract (P5 128 ->
    # 137, P5a 8 -> 12: upstream rc3's sector EDC and frame-read lines, the `-c`
    # disc choice and naming-scheme errors).
    # Then 1256 -> 1332: the decisions `.23`'s contract asks for, four strings it
    # dropped retained for `.22` (still `FORK_PIN`), four new P5a rows declined, and
    # its bare `%s` (the MusicBrainz submission URL) excluded from surfacing.
    # **1332 -> 1362** (2026-10-19): regenerated from `.25`'s contract (`round-35-lap-15-provider-contract-g3e978f9.md`), 142 P5 and 11 P5a; the nine argument errors their lap 15 S10 restored. Generated, not hand-grown.
    # **1362 -> 1421** (2026-10-19): six `.24` wordings `.25` reworded kept in `RETAINED_BEYOND_P5` with their reasons, since an install may still run `.24`, and the hand-kept "Offset is unset!" row removed now that `.25`'s P5 carries it.
    # **1421 -> 1599** (2026-11-03): regenerated from `.28`'s contract (`round-37-lap-04-provider-contract-gef413b1.md`), 161 P5 and 14 P5a, generated; five `.27` wordings `.28` dropped or reworded kept in `RETAINED_BEYOND_P5`, since `.27` is `FORK_PIN` and the default ripper until round 37 closes; and three new P5a rows decided in `P5A_NOT_RETAINED`; and `.28`'s lone closing quote excluded from surfacing with its reason, the fused cover-art exclusion replaced by why it left.
    # **1609 -> 1625** (2026-11-04): regenerated from `.29`'s contract (`round-38-lap-05-provider-contract-g2a06e064.md`), 162 P5 and 14 P5a, generated: the two cover-art refusals added, and libcdio's two messages published as composed rows (`cdio: "%s"`, `cdio error: %s`), so `.27`'s retained copies of those left `RETAINED_BEYOND_P5` and `.28`'s fragments (`cdio: "`, `cdio error:`) took their place with their reasons, `.28` being `FORK_PIN` until round 38 closes.
    # **1625 -> 1649** (2026-11-05): regenerated from `.30`'s contract (`round-38-lap-12-provider-contract-g0c276fc.md`), 166 P5 and 14 P5a, generated: the four new rows, `Error saving read %08X of track %i: %s!`, the two `--keep-every-read` refusals and `--read-vendor-settings needs --diagnostics: ...`, six lines each.
    # **1649 -> 1699** (2026-11-11): regenerated from `.31`'s contract (`round-39-lap-01-provider-contract-g6eacb8b.md`), 167 P5 and 19 P5a, generated: the `--reread-until-accuraterip needs -Z` refusal added; its five new P5a rows (the AccurateRip-matched end and four limit lines with the overrule clause) decided in `P5A_NOT_RETAINED` as -Z verdicts, each with its source line, and the two time-limit rows' reason corrected now that the securing pass sends the limit.
    # **1699 -> 1705** (2026-11-16): regenerated from `.34`'s contract (`round-41-lap-03-provider-contract-g3069c11.md`), 168 P5 and 19 P5a, generated: the one new row, `Invalid TOC: track %i starts at LSN %i, not after track %i at LSN %i!` (exit 74), six lines.
    # **1705 -> 1717** (2026-11-23): regenerated from `.35`'s contract (`round-42-lap-01-provider-contract-g11c2d91.md`), 170 P5 and 19 P5a, generated: the two new `Invalid pregap:` rows (exit 74, the fork's round 42 lap 1 S6), six lines each.
    # **1717 -> 1735** (2026-11-30, round 44 groundwork): two rows `.36`'s P5 dropped and `.35`, FORK_PIN, still prints, retained with their reasons (`RETAINED_BEYOND_P5`), so a user on `.35` never gets a bare Rip failed.
    # **1735 -> 1974** (2026-12-03, round 44's closing pin): regenerated from `.37`'s contract (`round-44-lap-05-provider-contract-g01fbb78.md`), 180 P5 and 20 P5a; eighteen `.35`/`.36` rows `.37` reworded retained with their reasons (`RETAINED_BEYOND_P5`), since `.35` is FORK_PIN, and its two new P5a rows decided in `P5A_NOT_RETAINED`.
    # **1974 -> 2018** (2026-12-09, round 45's build under test): regenerated from `.38`'s contract (`round-45-lap-09-provider-contract-g43349d5.md`), 183 P5 and 20 P5a; two `.37` rows `.38` rewords retained with their reasons (`RETAINED_BEYOND_P5`), since `.37` is FORK_PIN.
    # **2018 -> 2024** (2026-12-16, round 46's build under review): regenerated from `.39` rebuilt's contract (`round-46-lap-03-provider-contract-g8e710b4.md`), 184 P5 and 20 P5a: the one new row, `--stop-track-file needs a file name, and was given an empty one!` (exit 64), six lines.
    # **2024 -> 2066** (2026-12-24, R423): regenerated from `.40`'s contract as the fork's round 47 lap 3 S6 re-emits it (`round-47-lap-03-provider-contract-g9ff2d13.md`), 191 P5 and 20 P5a: seven messages the ripper already printed, six lines each.
    # **2066 -> 2072** (2026-12-27, R452): regenerated from `.41`'s contract (`round-48-lap-01-provider-contract-gb5be292.md`), 192 P5 and 20 P5a: one message more, the stop at a read answered with no disc present, six lines.
    # 2072 -> 2103 (.42's messages, 2026-12-29)
    "ripper_message_inventory.py": 2103,
    # 879 -> 886 (2026-09-06): delegating its absolute/traversal decision to
    # naming.path_escape_reasons while keeping its own user-facing wording.
    # **886 -> 896 on 2026-09-18**: the new field validated on its own
    # rather than folded in with its sibling — a path and a version are two
    # shapes, and one check loose enough for both checks neither properly.
    # **896 -> 922** (2026-09-24, #37 one home per setting): `field_error`, the ONE single-setting predicate the `set` verb and every save-as-you-change control share; it moved here from the runner so neither can restate it.
    # **922 -> 933** (2026-09-25, D14: control characters in the tag-only fields are replaced, and the report says so): `is_control_char`, the one definition both rules share.
    # **933 -> 947** (2026-09-25): `is_control_char` widened to C1 and U+2028/2029, with the reason; the one definition belongs beside the validators that use it.
    # **947 -> 1004** (2026-09-25, the property-test batches): three rules no longer crash (and so pass) on an unhashable choice, an unknown `~user`, or an over-long component; and `%%` no longer hides a segment from the reserved-name and trailing-dot checks.
    # **1004 -> 1024** (2026-09-25, D17, KDD-38): a crashing rule becomes a visible warning on its field instead of a silent pass, and the docstring says why it is not an error.
    # **1024 -> 1104** (2026-09-28, the round-28 Full run: five scripted refusals wrote nothing to the log): `log_refusal`, the ONE log line for refused input, and `_loggable_value`, its escaped head-and-tail bound. `field_error` calls it, so every single-setting writer logs without a caller remembering to. The input boundary is this module's job, so its log line lives here.
    # **1024 -> 1033** (2026-09-28, the `-Z` wording): `MAX_RETRIES_LABEL` and `SECURE_REREP_LABEL`, the row names the validator's messages use, so a renamed row cannot leave a message naming a control that is gone (it did, for a week).
    # **1033 -> 1129** (2026-09-28, Max retries vs the secure re-read): `_validate_secure_reread_ceiling`, the input-boundary half of the `-Z`/`-r` rule (the argv chokepoint is the other). It reports on both fields, says which settings actually send `-Z` and why Off is never judged, and warns on a pair with no room for one bad read. The rule itself is `cyanrip_cli.secure_reread_problem`; this is the Settings wording and the reasons.
    # **1209 -> 1233** (2026-09-30): the unsafe-verbs opt-in is refused while no unsafe verb is built, in the one module every value passes through (config file, a script's `set`).
    # **1233 -> 1208** (2026-09-30, the unsafe verbs removed on the maintainer's ruling): lowered: the unsafe-opt-in refusal went with the setting.
    # **1208 -> 1207** (2026-10-07, the inert Re-compress FLACs setting removed on the maintainer's ruling): lowered: the re-compress bool in `_BOOL_FIELDS`.
    # **1207 -> 1208** (2026-10-16, TASKS R20 part 2, round 35): `prefer_disc_isrc` among the booleans.
    # **1208 -> 1209** (2026-10-20, the owner's word "yes, read twice by default"): the new boolean setting in the validated list.
    # **1209 -> 1223** (2026-10-26, peer review 2.7): the album YEAR is refused when it is `.` or `..`, because `%y` (cyanrip's `{date}`) puts it in the path verbatim; `path_reference_issue` is the directory-reference half of `path_segment_issue`, called by the argv chokepoint and the track table.
    # **1223 -> 1224** (2026-11-05, TASKS R133, the automatic CTDB repair): the repair switch in `_BOOL_FIELDS`.
    # **1224 -> 1225** (2026-11-17, follow-up to UX review F1: No holds on later launches): `host_setup_declined` in `_BOOL_FIELDS`.
    # **1225 -> 1233** (2026-12-03, TASKS R201-R203): the image's cue styles as a choice, from `disc_image_cue.CUE_STYLES`, and the two new booleans.
    # **1233 -> 1266** (2026-12-05, TASKS R210): `cover_art_limit_issues` (0, or 100 to 10000 px) and its bounds, the input boundary for the new setting.
    # **1266 -> 1267** (2026-12-05): `rip_on_insert` joins the boolean rules (TASKS R214).
    # **1233 -> 1236** (2026-12-05, TASKS R217: the allowed output formats are FLAC plus the transcode adapter's, one list)
    # **1236 -> 1333** (2026-12-05, TASKS R216: `validate_extra_output_formats`, the list checked for type, length, character set and format, and the pair with the Output format)
    # **1333 -> 1334** (2026-12-05, TASKS R218: `m3u_playlist` in `_BOOL_FIELDS`)
    # **1334 -> 1345** (2026-12-07, TASKS R217: the Opus and Vorbis bounds, from the transcode adapter, and their two range rules)
    # Merged 2026-12-07 on r45-batch (r45-resetup, r45-quickwins and r45-outputs on round 44's close): the real count after the merge, 1267 -> 1379.
    # 1396 -> 1424 (R524: the two warnings about track codes)
    "settings_validation.py": 1424,  # 2026-12-24 (TASKS R431, the *Disc template* that no rip read is gone): -2.  # 2026-12-24 (TASKS R430, an unlisted disc is named after the titles you type): -2, the setting that did nothing is gone.  # 2026-12-16 (merge of R352 into 0.7.138): the real count after the merge, R352's boolean beside R43's and R318's.  # 2026-12-16 (merge of R43 into 0.7.138): the real count after the merge, R43's boolean beside R318's AAC bounds.  # 2026-12-16, TASKS R318: 1380 -> 1398, the AAC bitrate bounds and the refusal of two formats that write one extension (ALAC and AAC). 2026-12-14 (R348): +1, the import of `run_window_modal`, which every question here now runs through (it holds only the window that asked).
    # 2026-09-25: errors="replace" on the text-mode pipe (a byte that was not UTF-8 raised and ended the read); tests/test_inbound_text.py sweeps it.
    # **600 -> 601** (2026-10-27, external review item 3.3): `encoding="utf-8"` on each text-mode subprocess pipe, so the child's bytes are decoded as UTF-8 under any locale; one keyword per call, swept by `tests/test_inbound_text.py`.
    "sleep_inhibit.py": 601,
    # **794 -> 824 on 2026-09-12** (+30): `RIG_PARENT_NAME` and `tests_dir()`,
    # the single deletable directory every rig artifact of ours now lives under,
    # on the maintainer's "stop polluting my home directory" instruction. The
    # constant is four lines; the rest is why -- that the timestamping was never
    # the problem, that the name deliberately mirrors the fork's `~/cyanrip-rig`
    # because one operator holds both rigs, and that `~/Music` is a library rather
    # than a workspace. Not extracted: a two-line helper in its own module would
    # be splitting to hit a number, and this module already owns every other
    # answer to "where does a session put things".
    # **824 -> 833 the same day** (+9): the bundle's no-Downloads fallback moved
    # from `$HOME` into the same one directory. It used to drop a tarball loose in
    # the home folder once per run on any machine without a Downloads folder --
    # the other half of the same instruction, found by sweeping for every
    # HOME-derived write rather than fixing the two loudest.
    # **833 -> 851 (2026-09-24)**: everything an acceptance run makes in ONE
    # session folder (maintainer: *"stop polluting my home folder, keep this all
    # contained to 1 folder"*). The layout gains `evidence`, `run_dir` and `rips`, and
    # the stager refuses a rip folder by name — the rule that keeps album artwork out.
    # **851 -> 861 (2026-09-24, the 0.6.55 acceptance bundle)**: `SessionLayout.rip_bundles`,
    # so each rip's own bundle lands in the one session folder too.
    # **861 -> 863 (2026-09-27, `--run-script` reaches the packaged scripts)**: the
    # shipped-scripts directory name now comes from `uiscript.find_script`, whose
    # resolver falls back to it — one import and one comment line saying so, so the
    # menu and the command line cannot name two directories.
    # **863 -> 932 (2026-09-28, the Full run's P3 folders)**: the album scan's second
    # marker, a log cyanrip itself wrote (`RIPPER_LOG_GLOB`, `_is_ripper_log`), so a
    # script `cyanrip` verb's folder — no app rip, so no `*.platterpus.json` — reaches
    # the bundle's strict album channel. It is the same scan's other half, not a job.
    # **932 -> 974** (2026-10-05, the 2026-10-04 run's bundle packed around a live rip): how long a finished session waits for its rip to stop (`rip_wait_s`, derived from the app's own wait for a cancelled rip's log) and the ripper processes the host sees as the bundle is packed (`ripper_processes_fact`), Qt-free here beside the facts they join.
    # **974 -> 1053** (2026-10-05, the same reading): `session_diagnostics_records` and `_record_facts`, so the session bundle carries every rip's `-j` record through the strict single-file route and names their absence when rips landed and none did. The album scan's sibling: the same "discovered, not remembered" job over the same roots, so it lives beside it.
    # **1053 -> 1069** (2026-10-06, KDD-41 C4 (b), the unknown-disc acceptance script): `UNKNOWN_DISC_SCRIPT_NAME`, `ACCEPTANCE_SCRIPT_NAMES` and a `name` on the two packaged-script lookups, so both scripts have their one name in the one place the session reads it.
    # **1069 -> 1076** (2026-10-14, TASKS R9): the MANIFEST's `ripper -j records missing` line, delegated to `record_fate.record_absences` with the session's own report glob.
    # **1076 -> 1088** (2026-10-26, run B of the 0.7.112 Full runs): `post_rip_wait_s`, the bound on how long a finished session waits for the last rip's post-rip checks, beside `rip_wait_s` which bounds the wait for the rip.
    # **1088 -> 1116** (2026-11-03, review B8): `_stage` names a rotation older than the session and records each staged member's line, so `SOURCES.txt` is rendered from the bundle's verdicts through `late_text`; the record itself moved to `session_sources_record.py`.
    # **1116 -> 1123** (2026-11-11, round 39 lap 1 S10): the record scan's cap 80 -> 400, with why: every chase read now keeps a record, and section R's five rips each chase.
    # **1123 -> 1124** (2026-11-26, TASKS R200, the fork's round 42 lap 5 S6: the bundle a run names is kept until the next run's): the session's bundle is a run's.
    # **1124 -> 1126** (2026-11-30, TASKS R251): the session's wait for a cancelled rip adds the worker's wait for the drive to be released, so the two cannot drift.
    # 1191 -> 1182 (a test cut short gets its file to send, TASKS R510)
    # 1182 -> 1176 (the clean-up covers what the app does not need and says what it leaves out, TASKS R509)
    "test_session.py": 1176,  # 2026-12-27 (TASKS R462): +6, the problem log and its backups are among a run's sources.  # 2026-12-26 (TASKS R442): down, a session's folder is handed in and no longer worked out here.  # 2026-12-23 (TASKS R409, how long that wait may be): +13.  # R404 (2026-12-21, KDD-53): +3, drive setup's kept raw records travel in every session bundle, beside the drive-speed history.  # R363 (2026-12-16): +21, `finish_session` takes the run's records from the one list both bundle paths build from (`run_bundle_records`), and its late records are written by the function the script console's bundle calls too; the docstring says so. R355 (2026-12-14): +3, the real section times history travels in every run bundle, beside the drive-speed history. R355 (2026-12-14): +36, the album scan's cap raised to the records' with why, and RIPLOGS.txt wired into the session's bundle (its logic is `rip_log_tally.py`). R270 (2026-12-05) 1149 -> 1156: every bundle carries the drive-speed history, and a run's own bundle the settings, components and diagnostics
    # **419 -> 422** (2026-10-05, every label given its text by `setText` states its format, tests/test_labels_given_text_later_state_their_format.py): the per-row status label, which shows the installer's own error, states PlainText, with the comment saying why.
    # **422 -> 457** (2026-12-17, TASKS R384): a failed install's whole message on a line of its own under the row (`_error_label`, wrapped, PlainText, selectable), replacing the 57-character cut, with why.
    "ui/dialogs/pending_installs.py": 493,  # 2026-12-26 (TASKS R443): +36, `_let_go_of_install_thread`, two thirds of it the reason; it belongs here because this is the one window whose worker has a `deleteLater` as well as a reference.
    # **new at 372** (2026-10-05, KDD-41, the side margin): crossed ~300 with the
    # step that shortens a title too wide for it. Kept as one module: it has one
    # job, fitting a `QMessageBox` to its screen, done through the inputs Qt's own
    # sizing pass reads (title, label width, scroll area). Each step depends on the
    # previous one's measurement of the same box, and on the two Qt internals the
    # module docstring names, so splitting the steps would put one sizing pass in
    # several files.
    # **372 -> 438** (2026-10-05, TASKS D4): a fit now first undoes an earlier
    # one (`_undo_an_earlier_fit`: the title, the label's width, and the label
    # released from the scroll area with `takeWidget`), and a watcher made for an
    # earlier screen can be stood down. The scroll area and the fit call each
    # other (fit -> scroll -> watcher -> fit), so the area could only move out
    # with the fit passed in as a callback; one module reads more plainly.
    "ui/dialogs/message_box_fit.py": 438,
    # **new at 448** (2026-09-24, #37 one home per setting): still one window's layout. It gained the two update
    # channels (they live above the checks they steer), a Drive section holding
    # the read offset's status, Set up drive… and Diagnose drive access…, and
    # `set_locked`, the rip lock that reaches a window already open. Every action
    # still delegates to the window; nothing here decides anything.
    # **448 -> 427** (2026-09-28): down — `dependency_summary_line` moved to
    # `ui/dependency_check_status.py`, beside the marker vocabulary it uses.
    # **427 -> 492** (2026-09-28, the same report): the dependency button greys and reads
    # "Checking dependencies…" while a check the user asked for runs, from BOTH of its
    # conditions (a rip ending must not re-arm it mid-check), and `refresh_dependencies` is
    # finally called, through `show_dependency_check_finished`.
    # **492 -> 506** (2026-11-13, each drive rips at its own read offset, the owner's rule of 2026-11-12): the read-offset line reads the selected drive's offset through a reader the window passes, since each drive keeps its own.
    # **506 -> 522** (2026-11-17, UX review of 0.7.127), W2: the ripper line reads "Tested build: … approved for this version of Platterpus" and keeps the handshake round in a tooltip, so it builds its own status label rather than passing a string.
    # **522 -> 577** (2026-11-17, UX review of 0.7.127 L2, TASKS R183): each item is a row, its status on the left and a normal-size button on the right, with `_COMMITS` naming the one button held to the commit size; and `_grow_to_fit`, which gives the window the height a status line needs when it changes while open (a long dependency report otherwise scrolled the narrower status column).
    # **577 -> 603** (2026-11-25, TASKS R248, the owner after reinstalling: say when there is nothing to redo): the Drive row leads with whether drive setup has anything left to do and the Setup row says whether setup has, each through a reader the window passes; the Setup line re-renders with each dependency check.
    # R264 (2026-12-04) 603 -> 601: add app shortcut asks first, so it is a normal-size button
    # **603 -> 581** (2026-12-04, TASKS R262): down: one cyanrip button, and its beta tick-box moved into Change cyanrip build….
    # **-> 579** (2026-12-04, r45-buttons merged with the session branch): R262's changes and R261/R264's together.
    # **0 -> 340** (2026-11-25, TASKS R248, the owner after reinstalling: say when there is nothing to redo): one job, whether the installation is whole. The acceptance run's checks and the two lines Setup & Updates shows read the same `DriveSetupFacts`, so moving the lines to a module of their own would put two answers to one question in two files.
    "install_health.py": 426,  # 2026-12-28 (TASKS R473): +4, a traceback keeps its last line, the one naming the error.  # +83 2026-12-05: the drive facts say whether the measurements are current, and the acceptance run's `drive-setup` record (R310)
    # **454 -> 479 on 2026-09-12** (+25): `_transcript_save_default()`. The "Save
    # the transcript" dialog proposed `~/platterpus-transcript.txt`, i.e. a file
    # in the home directory. A save dialog only PROPOSES, which is why this was
    # the mildest of the three offenders and why it was still fixed: "we only
    # suggested it" is how a default becomes the thing everybody has. It asks the
    # same `downloads_dir`/`rig_parent` pair the evidence bundle asks, so the two
    # cannot disagree about where a deliverable belongs.
    # **479 -> 494 (2026-09-24)**: everything an acceptance run makes in ONE
    # session folder (maintainer: *"stop polluting my home folder, keep this all
    # contained to 1 folder"*). The one-shot hand-off of that folder to the next
    # run, and why it is one-shot.
    # **494 -> 509** (2026-09-24): `size_next_run`, the one-shot run-size hand-off beside `contain_next_run_in`.
    # **509 -> 548** (2026-09-24, #37 one home per setting): the console hosts its three test-script settings (in `script_settings_box.py`, split out so the console stays about running) and never replaces a typed batch when the startup script changes.
    # **548 -> 565** (2026-09-24, #37, caught by `tests/test_ui_conformance.py`): the intro and script settings scroll in a `FitScrollArea` so Run and the transcript keep their room on a Steam Deck at 150% text, where the new settings group squeezed three buttons to 12 px.
    # **565 -> 570 (2026-09-24)**: `refresh_settings`, the pass-through the window
    # calls so the console's own script options follow a script's `set`.
    # 570 -> 571 on 2026-09-28 (+1, the import: every stock message box goes through `ui/message_boxes.py`, so its text is shown as written (PlainText) and never read as markup).
    # **571 -> 612** (2026-09-30): `close_for(reason)` and a `reject()` that refuses Esc during a run, plus where a close came from: the console's own close handling (the fork's round 30 S25).
    # **612 -> 604** (2026-09-30, the unsafe verbs removed on the maintainer's ruling): lowered: the console's `allow_unsafe` and its read-only box went.
    # **604 -> 608** (2026-10-06, TASKS D6 "The acceptance run's overall estimate"): the console shows the run's estimate before the first step's line; the estimate itself is `uiscript/run_estimate.py`.
    # **608 -> 569** (2026-11-23, TASKS R188): lowered: the Load… button, the start-up settings box and its refresh went to the Run tests screen; `name_next_run` came in, the test name a session hands the runner.
    # **569 -> 571** (2026-12-04, TASKS R260): the console shows the runner's `announced` line, `swap-disc`'s instruction while it waits.
    # **571 -> 611** (2026-12-04, TASKS R263): the run's progress line kept on show under the buttons (`_status_line`, `_refresh_status`, a one-second timer): the section, the time left, and a disc swap's countdown.
    # **571 -> 617** (2026-12-04, TASKS R262): the console's Run starts a test session through the window's `start_session`, at the size Run tests chose; `run_now` still runs directly, for the session and `--run-script`.
    # **-> 621** (2026-12-04, r45-buttons merged with the session branch): R262's changes and R261/R264's together.
    # **-> 661** (2026-12-04, r45-eta merged with the session branch at b4934f92): R263's changes and R261/R262/R264's together.
    # **661 -> 680** (2026-12-04, TASKS R265's X7): the *I pressed the eject button* answer, shown only while `press-eject-button` waits, so no dialog waits for a person.
    "ui/dialogs/script_console.py": 723,  # 2026-12-28 (TASKS R507): +1, the by-hand button says what its click means, and hides where nothing needs one.  # 2026-12-26 (TASKS R442): -1, the transcript is saved in the one folder of files to send.  # 2026-12-26 (TASKS R436): +2, the session's rips folder is handed on with its run folder.  # 2026-12-19 (TASKS R388, the Full run asks for discs by what they are): +28, the *This disc is damaged* button the disc loop offers while it waits, shown and labelled from the runner's own state (no dialog, never waited for).  # 2026-12-14 (merge of 0.7.137's harness and menus work): both, the real count after the merge. 2026-12-14 (R348): +1, the import of `run_window_modal`, which every question here now runs through (it holds only the window that asked). R353 (2026-12-14): +8, the console keeps its notice window and refreshes it with the status line; the window and its words are `run_notice_window.py` and `uiscript/run_notice.py`. R270 (2026-12-05) 680 -> 684: every bundle in the one folder of files to send, named for what it is
    # **413** (2026-11-23, TASKS R188, new; 409 before its two pages were top-aligned): ONE screen, the owner's design, and one job: choose a test and start it. Its three tabs share one choice, one summary box and one Run, so splitting a tab into a module would split that one state; the choice's logic (`uiscript/chosen_test.py`) and the start-up box (`script_settings_box.py`) are already out of it.
    # **413 -> 419** (2026-12-03, TASKS R256): the Combination tab's tick-boxes go into a `ColumnFlowLayout` (its import, the attribute a test reads, a two-line why), and a second refit once a tab change has updated the summary box (`CurrentPageTabWidget.refit_window`); the layout itself is its own module, `ui/dialogs/tick_box_columns.py`.
    # **419 -> 426** (2026-12-04, TASKS R263): takes the drive's reading speed, so each test's length in the list is worked out at it.
    # **426 -> 429** (2026-12-04, TASKS R263): Qt's standard Close instead of a hand-made one (tests/test_screen_consistency.py).
    # **429 -> 427** (2026-12-05, TASKS R224): down: its private commit height is the shared one now.
    "ui/dialogs/run_tests_dialog.py": 456,  # 2026-12-28 (TASKS R165): +12, the line saying a newer Platterpus is out.  # 2026-12-23 (TASKS R413, the list's lengths from the estimate's own inputs): +4.  # 2026-12-16, TASKS R137: 438 -> 440, the opening line is one line, with why (the Any drive row needed its 14 px at the 1,100 px cap). 2026-12-14: 434 -> 438, R294: the opening line says the file goes to a new GitHub issue. 2026-12-09: 425 -> 434, R303: the C2 line is a developer's tool with its GitHub address, selectable. R324 (2026-12-09): -2, the scripts-folder sentence moved to the Script file tab.
    # **new at 339** (2026-12-04, Combination tab fit): one job, sizing a dialog to its content and the screen; the widening that settles the height back below the cap needs this module's own `_unmet` and `_grow_by_unmet`, so a separate module would import this one and be imported by it.
    # **new at 310** (2026-12-17, TASKS R383): crossed 300 with `event`, the
    # hook that grows a dialog for content that appeared after it opened. One
    # job still, sizing and placing a dialog over its window; the rule itself
    # is in `fit_reassert.grow_if_prose_clipped`, so the hook is 13 lines.
    "ui/dialogs/centering.py": 310,
    # 503 -> 508 (2026-12-29 (TASKS R523): why the list asks for 800 px.)
    "ui/dialogs/fit_scroll_area.py": 508,  # 2026-12-17: 501 -> 503 (R383): the fit's height cap comes from `fit_reassert.height_cap`, the one copy the growth after the fit reads too. 2026-12-14: 395 -> 501 (R284): `RowsWrappedList`, a list whose rows wrap at its width and which is as tall as its rows, beside the other view sized to its content. 2026-12-10: 384 -> 395, the view measures at its real width (CI 3.12 opened About at the cap). 2026-12-09: 339 -> 384, R283: DocumentSizedBrowser, a text view that asks the fit for its document's height.
    # **319 -> 320** (2026-09-24, the sweep that retired the old ripper's name): comments now name the old ripper by its role rather than its name, which reflowed a few lines.
    # **320 -> 366** (2026-09-27, cover art moves to the album): the panel owns its right-click menu's wiring — the album actions it is handed, the background and per-value connections, and why. Building the menu (Copy, Select All, the popup) is its own module, `ui/album_menu.py`, so what grew here is only what the panel must hold.
    # 366 -> 377 on 2026-09-28: `set_disc_info_retrying`, the panel's "trying again automatically" state beside the error state it precedes (a failed disc read is now retried; disc_probe_retry).
    # 377 -> 396 on 2026-09-28: `set_no_disc` (a removal said nothing but dashes) and every value label pinned to PlainText, since the error line carries the ripper's own words (TASKS' unswept QLabel row names `ui/disc_info_panel.py`).
    # **396 -> 404** (2026-10-05): `clear_disc_state(keep_drive_rows=)`: a disc leaving the drive keeps the drive's own offset and cache rows, which nothing refilled (2026-10-04 rig runs).
    # **404 -> 410** (2026-10-21, TASKS R13): the AccurateRip row counts audio tracks only.
    # **410 -> 424** (2026-11-03, TASKS R113): the AccurateRip row takes the disc's track count and names a subset rip as the last rip's, never as the disc's, and counts one track in English.
    # **424 -> 438** (2026-11-03, TASKS R112, review A1/A2/B1 of that day's Full run: one verdict for a track AccurateRip contradicts, on every surface): the AccurateRip row names a contradicted track, and `clear_accuraterip_result` blanks it when a rip starts.
    # **438 -> 622** (2026-11-23, UX review of 0.7.127 M1, TASKS R179): the disc IDs, the AccurateRip row and the cache-defeat row fold into a **Disc details** row (`set_details_expanded`, the toggle, its ⚠ marker when a folded row holds a warning, `details_toggled` for the window's splitter) and the panel keeps its minimum height at its rows' height-for-width (`event`), since its share of the split is 0. Mostly the comments saying why; the rows are the same rows, in one form.
    # 775 -> 782 (2026-12-29 (TASKS R532, issue #738: a disc scan ends when the drive stops answering, not at 300 s))
    # 782 -> 783 (2026-12-29, R532's review: the second look is not a scan, main_window_disc_text.py)
    "ui/disc_info_panel.py": 783,  # 2026-12-28 (TASKS R176): +37, the disc's own catalogue number as a row of Disc details, there only while the disc in the drive has one, and taken away by every reset.  # 2026-12-24 (TASKS R418, a drive that goes away): +9, `set_drive_line`, which rewrites the Drive row and clears nothing.  # 2026-12-16: 694 -> 714, R209: *Use CTDB's cover* beside *Set cover art from file…*, hidden unless CTDB offers a cover the archive lacks, and its signal. 2026-12-14: 680 -> 694, R351: a window-owned album action added from a mixin (the tag view). 2026-12-14: 622 -> 680, R350: the Cover art line, Set cover art from file… beside it, and the thumbnail at the right.  # 2026-12-28 (TASKS R457): +15, the *Slower when asked* row.
    # **500 -> 577** (2026-09-24, #37 one home per setting): the read offset's ONE home now holds its Apply tick-box and the legacy ripper-config offset line, both moved from Settings, with the tooltip the offset's control had there.
    # **577 -> 583** (2026-09-24, #37, caught by `tests/test_ui_conformance.py`): the legacy ripper-config offset line shows only when a legacy offset exists; its "none set" was noise to most users and the line that clipped the intro on a short screen.
    # **583 -> 561** (2026-09-24, the sweep that retired the old ripper's name): down: the old ripper's config reader, kill pattern or reference line was removed.
    # **561 -> 577** (2026-09-28, every label built from a value states its format): its three labels state PlainText or RichText, the drive's vendor/model is html-escaped into the RichText one, and each site says which parts are ours (tests/test_labels_state_their_text_format.py).
    # **577 -> 581** (2026-10-05, every label given its text by `setText` states its format, tests/test_labels_given_text_later_state_their_format.py): the status label, fed by the detection worker, states PlainText, with the comment saying why.
    # **581 -> 665** (2026-11-12, TASKS R53, the cache check once per drive): the decisions are in `cache_check_plan.py` and the starting, describing and stopping in `drive_setup_auto_check.py` (a mixin); what stays is what only the dialog can hold: the three constructor inputs, the Skip button's place in the button row, the first-show hook, the worker start shared by the button and the automatic run, and the finish slot's "stopped" wording.
    # **665 -> 666** (same day): `showEvent` takes a typed `QShowEvent`, so it needs no reason-less `type: ignore`.
    # **666 -> 720** (2026-11-17, UX review of 0.7.127), F5: the empty results box is hidden when there is no offset finder and revealed (with the minimum re-derived) when a cache check reports; Save offset is the default button; "✓ Offset applied" beside the field, cleared when the field or the tick-box stops matching; "the ripper", not "this backend".
    # **720 -> 725** (2026-11-25, the owner's log): the `drive_busy_now` input, so
    # Analyze cache asks whether the drive is busy when pressed; the waiting itself
    # lives in `drive_setup_auto_check.py`.
    # **725 -> 739** (2026-11-25, TASKS R245, the owner's log: a disc read must not start beside Set up drive's check): `drive_released` and `check_holds_drive`, which the window asks before it reads a disc.
    # **739 -> 821** (2026-11-25, TASKS R150, PLANNING KDD-50: Set up drive measures the offset with cyanrip's `-f`): the intro for a backend that measures both, the offset button and its label, what each button runs, and the result text for a found offset and an offset-only run.
    # **821 -> 832** (2026-11-26, the fork's round 43 lap 1 S39: the owner's log showed the probe's end and not its start): each run logs its start and what it measures.
    # **new at 529** (2026-12-05, TASKS R207): one window, Find the release by hand: three ways to ask, the candidates and their fit, the question before a release that does not fit, and its own search thread's teardown. The input checks, the fit and the worker are already their own modules (`release_query.py`, `release_fit.py`, `workers/mb_search_worker.py`); what is left is the one dialog.
    "ui/find_release_dialog.py": 529,
    # **867 -> 869** (2026-12-05, TASKS R307): its committing button takes the shared 44 px height, with why.
    # (r45-quickwins) +35 2026-12-03: asks for the declarations once, says them, and shows what the drive keeps after an offset search (R152, R250)
    # Merged 2026-12-07 on r45-batch (r45-resetup, r45-quickwins and r45-outputs on round 44's close): the real count after the merge, 899 -> 901.
    # NEW 2026-12-24 (TASKS R418), 293 -> 322: `mark_not_answering`, and `populate`
    # can select a named drive (one that came back under another device name). Both
    # are the list's own entries and selection, the one job this widget has.
    "ui/drive_picker.py": 322,
    "ui/drive_setup_dialog.py": 1072,  # 2026-12-28 (TASKS R457): +23, the reading-speed check's button, run and result through `drive_setup_speed.py`.  # 2026-12-28 (TASKS R499): +15, the window says when what it has was not saved, and no longer "Saved" of a refused offset.  # 2026-12-21 (TASKS R404, KDD-53): +28, a finished run says when the project has not tested this drive and, when it finished with issues, how to report it (`_with_report_lines`), and a run that raised says so in its own words.  # 2026-12-21 (TASKS R399): 1008 -> 1006, comments that called cyanrip the backend with no offset finder say what is true since R150, and the button-label helper is public so the main window's messages name the button.  # +84 2026-12-14 (R345): the known-offset line is worded from what the drive keeps and re-worded as saves happen; the results box is sized to its text. +23 2026-12-12: a pressed run during a review measures everything and ends it (the owner: setup never cleared "older setup"). +35 2026-12-03: asks for the declarations once, says them, and shows what the drive keeps after an offset search (R152, R250); +32 2026-12-05: review mode: re-measures everything and reports `review_completed` (R310)
    # **341 -> 342** (2026-09-25, Critical rule #9: Qt has no "detach"): the teardown comment now says the dialog ABANDONS a running thread and keeps its reference, which reflowed one line.
    # **342 -> 353** (2026-09-28, every label built from a value states its format): the intro states RichText, and `SetupCopy.intro` documents that it is markup whose builders must escape what they interpolate.
    # **353 -> 384** (2026-10-05, the setup wizard's intro shows its list as a list): the intro's line breaks are `<br>` (markup reads a `\n` as a space, so its list showed as one paragraph), and `ripper_update_copy`, the update's words moved here from `main_window_update.py` so they are built beside the `SetupCopy` contract and can be tested without a main window.
    # **384 -> 388** (2026-10-05, every label given its text by `setText` states its format, tests/test_labels_given_text_later_state_their_format.py): the status label, which quotes a step's own words, states PlainText, with the comment saying why.
    # **388 -> 546** (2026-11-17, UX review of 0.7.127), F3: a failed step leads with a plain sentence and an action (the mapping itself is its own pure module, `deps/setup_failure_text.py`), keeps the step's raw words in a details line, offers **Open log**, shows elapsed time beside the bar while setup runs (`format_elapsed`), and gives one time estimate in the README's words. What stayed here is what only the dialog can hold: the widgets, the timer and the rendering.
    # **388 -> 393** (2026-11-17, UX review of 0.7.127 F1/F2/F4: answering No to the first-run setup question means no): the step log is hidden until a step reports, so the wizard does not open on an empty box.
    # **merged 551** (2026-11-17): both UX-review branches grew this file; the count is the merged file's `wc -l`.
    # **551 -> 555** (2026-12-04, TASKS R263): the intro and the ripper-update intro say the guide's "up to twenty minutes", with the comment naming the figure's source.
    # **-> 584** (2026-12-04, r45-eta merged with the session branch at b4934f92): R263's changes and R261/R262/R264's together.
    # 593 -> 597 (2026-12-28, TASKS R517 to R520: a move that keeps one whole copy is asked to stop, setup says up to twenty minutes from one place, and a button's height)
    "ui/host_setup_dialog.py": 597,  # TASKS R292 (2026-12-16): 584 -> 593, the elapsed clock returns the run's total, the end of a run keeps it (`setup_runs`) for the Full acceptance run to read back, and each copy says which kind of run it is (setup, or a cyanrip build install). R264 (2026-12-04) 551 -> 580: the setup window opens at its content's height
    # **1558 -> 1572 on 2026-09-08**: the `Help → Install a cyanrip build…`
    # action, plus the paragraph saying why a SECOND ripper entry exists — the
    # update check reads the fork's release manifest and cannot offer a build the
    # fork never published, which is the abort that ended three overnight runs.
    # Menu wiring lives with the menu; the dialog is its own module.
    # **1572 -> 1579 on 2026-09-15**: initialising the START-time settings snapshot
    # and the post-rip pending/superseded ledger beside `_rip_generation`, which is
    # the field they exist to correct. Seven lines, and splitting them from their
    # sibling would be the drift.
    # **1579 -> 1578 on 2026-09-15**: one line, the `_last_derived_verify_result`
    # initialiser, struck with the eight sibling fields the album now owns.
    # Recorded because the ratchet's own non-triviality twin refuses HEADROOM:
    # a count left above the file's real length is room to grow unnoticed.
    # **1578 -> 1562 (2026-09-21): it SHRANK.** Six menu items became one, so the
    # ratchet comes down with it — a recorded count above the real length is
    # silent room to grow, which the sibling test refuses for exactly that reason.
    # **1562 -> 1566 (2026-09-23)**: the dependency-check comment corrected (it
    # named a Settings button as the only door), and Settings' OK applies edits.
    # **1566 -> 1601 (2026-09-24)**: the page scroll area. The window's own
    # central widget, so it belongs in the constructor that builds the widget
    # tree — and it must be built top-down there, every child created in its
    # final parent, because the other order segfaults under PySide6's garbage
    # collector (the comment saying so is most of the growth). Plus three lines
    # of Alt-key notes on the menu items whose letters moved, beside those items.
    # This number was exceeded by commit 641a884 and pushed without a green
    # suite; the check that would have caught it had been stopped.
    # **1601 -> 1609 (2026-09-24, the 0.6.55 acceptance bundle)**: the release picker and
    # Settings dialog are freed after use (four and two were left alive, hidden).
    # **1609 -> 1611** (2026-09-24): the acceptance menu item gets a no-argument slot, so `triggered`'s bool never lands in `size`.
    # **1611 -> 1616** (2026-09-24, #36): the per-instance dependency-check listener list, and About gets its recheck hook.
    # **1616 -> 1599** (2026-09-24, #37 one home per setting): down: Settings' opener moved to `main_window_settings.py`, and Diagnose drive access… left the Tools menu.
    # 1599 -> 1600 on 2026-09-25: a drive change forgets the release detail with the release id.
    # **1600 -> 1675** (2026-09-25, TASKS `stateful:answered-implies-answerable`, `stateful:table-immutable-during-rip`, `stateful:no-modal-during-rip`): a failed release FETCH now un-answers the disc in its own handler, a redundant lookup failing no longer overwrites the chosen release, and `_rip_holds_the_track_table` keeps every MusicBrainz answer off the table and out of a modal while a rip runs. These are the MusicBrainz slots, which live here.
    # **1675 -> 1700** (2026-09-27, TASKS `stateful:one-picker-per-scan`): `_on_mb_releases` declines a second lookup's candidates for a disc whose release picker is still open (they land inside its nested event loop), and `_mb_picker_open_for` lives exactly as long as the picker's `exec()`. The guard belongs beside the one it completes, in the same slot.
    # **1700 -> 1708** (2026-09-27, TASKS rig run 2026-08-20): the rescan's superseded disc probe is stopped with `superseded_by=`, so its planned abandonment logs at INFO rather than as a WARNING; the call wraps to four arguments and gains a two-line reason.
    # **1708 -> 1718** (2026-09-27, D4 A): the Tools → Advanced ▸ submenu the two test tools moved into, and the eight-line comment saying why and why its Alt-letter is free. Menu construction lives in `_build_menus`, so it grows where the menu is built.
    # **1718 -> 1731** (2026-09-27, cover art moves to the album): the one cover-art QAction is handed to the disc panel as well as Tools, with the comment saying the Tools entry is transitional and exactly how to remove it in 0.6.63.
    # **1731 -> 1732** (2026-09-27): that comment names the check that fails the 0.6.63 bump while the Tools entry remains.
    # **1732 -> 1745** (2026-09-28, rig report "restart the app"): the disc-read retry's state and single-shot timer are built with the window's other timers, `closeEvent` stops it, `_start_disc_info` opens a new retry budget for every read that was ASKED for, and `_on_disc_info_failed` hands the failure to the retry instead of ending on an error line.
    # 1745 -> 1749 on 2026-09-28 (code review R0): a successful disc read tells the media watcher a disc is in, so a retry that read the disc is not followed by a phantom insertion and a third read.
    # **1749 -> 1748 (2026-09-28, 0.6.63)**: the transitional Tools entry for Set cover art from file… left, with the Guide sentence that named it.
    # **1748 -> 1797** (2026-09-30): the confirmation before a close from outside or File -> Quit ends a rip or the acceptance test, beside the `closeEvent` it guards (the fork's round 30 S25).
    # **1797 -> 1800** (2026-10-05, TASKS.md, *Found while integrating*, item 1): `_last_reread_agreements` initialised beside `_last_swapped_tracks`.
    # **1800 -> 1810** (2026-10-06, KDD-41 C4 (b), the unknown-disc acceptance script): the menu action, beside the full run's, and in the rip lock with it.
    # **1810 -> 1825** (2026-10-07, KDD-42 W6): Help → Getting started, first in the Help menu, its handler beside the other Help slots, and the kept non-modal window it raises rather than duplicates.
    # **1825 -> 1819** (2026-10-07, the inert Re-compress FLACs setting removed on the maintainer's ruling): lowered: the `flac_recompress_done` signal and its connection.
    # **1819 -> 1821** (2026-10-19, TASKS D2, `disallow_any_generics` retired): the imports for the typed `_last_*` working copies.
    # **1821 -> 1833** (2026-10-26, run A on 0.7.112, the drive flicker): `DiscReturnMixin` in the class list and its import, `_parked_disc` initialised beside the disc-id fields it parks, a drive change (Rescan) dropping it, and `_on_disc_info_ready` restoring the same disc's release instead of a new lookup. The logic is in `ui/main_window_disc_return.py`; these are the call sites it needs on the window.
    # **1833 -> 1869** (2026-10-26, run A on 0.7.112, the script's `rescan` then `pick-release`): a new disc scan closes the release picker an older scan left open (`_close_superseded_picker`, called where a new read request begins), each picker carries the scan that asked it, and the slot logs a superseded close apart from a cancel. These are the MusicBrainz slots and the picker they own, which live here.
    # **1869 -> 1792** (2026-10-29, TASKS R96): down: the release picker and `_close_superseded_picker` moved to `ui/main_window_picker.py` (`ReleasePickerMixin`), so the picker can wait for the main window; the slot keeps one call and the one-held-picker guard.
    # **1792 -> 1791** (2026-11-03, TASKS R96): down: the unknown-album offer's guard moved into `ReleasePickerMixin._hold_unknown_album_offer`, so `_handle_no_mb_match` makes one call.
    # **1792 -> 1795** (2026-11-03, TASKS R62, who cancelled a rip): `_rip_cancel_cause`, declared beside `_rip_cancelled`, and its import.
    # **1794 -> 1809** (2026-11-03, TASKS R107): the first-run offer runs on a child timer of the window, so it cannot fire on a torn-down one, and six config writes go through `_save_config_or_report`, which logs a failed write instead of raising into Qt.
    # **1809 -> 1821** (2026-11-03, TASKS R118): `closeEvent` logs a failed report flush instead of raising it into Qt, which left the close half done and failed every Python event filter Qt called while the exception was pending.
    # **1821 -> 1855** (2026-11-03, the owner's screenshot on 0.7.117, the rip pane's Tracks table at ~1.5 rows): `_PANE_SHARES` 0.40/0.40 -> 0.30/0.50 with its measurement, and `_default_pane_sizes`, which lifts the disc-info pane and the track list to their floors from the rip pane, so the bigger share cannot take the track list back to two rows on a small screen. Beside the split it computes.
    # **1855 -> 1856** (2026-11-04, TASKS R128 (b)): the close hands its shared `ShutdownDeadline` to the report flush, and the comment says the flush has no bound of its own.
    # **1856 -> 1872** (2026-11-05, TASKS R133, the automatic CTDB repair): the repair's state, its `stop_thread` in `closeEvent` and the outcome recorded before the flush.
    # **1872 -> 1878** (2026-11-05, the rig's in-container cyanrip left reading after a cancel): `closeEvent` frees a cancelled probe's drive as exit work, and `_start_disc_info` hands the superseded probe's drive to the new worker to free first; the decisions live in `main_window_drive.py`.
    # **1878 -> 1883** (2026-11-12, TASKS R53, the cache check once per drive): `CacheCheckMixin` in the class list and its import, and the disc-read success slot telling an open Set up drive that a CD has been read.
    # **1883 -> 1887** (2026-11-17, UX review of 0.7.127 A2, TASKS R183): the Rip menu, which `_build_menus` has to build because `tests/test_help_documents_the_menu.py` reads the menu out of this file; its wiring lives in `RipControls.bind_start_action`, and the redundant local `QKeySequence` import went to pay for part of it.
    # **1887 -> 1941** (2026-11-23, UX review of 0.7.127 M1/M2, TASKS R179): `_PANE_SHARES` 0.20/0.30/0.50 -> 0.00/0.60/0.40 with its reasoning, the disc panel's floor read by height-for-width (`_panel_height`), `_on_disc_details_toggled` (the splitter gives the panel its new height from the track list), and the one connection that hands the rip pane's per-track cells to the one track table.
    # **1941 -> 1945** (2026-11-23, R181 follow-up): `_finished_line`, the finished rip's status line and its inputs, kept so a confirmed CTDB repair can rebuild it.
    # **1945 -> 1937** (2026-11-23, TASKS R188, merged onto the above): lowered: Tools → Advanced holds one Run tests… item where it held two acceptance items; the mixin it opens is `main_window_run_tests.py`.
    # **1937 -> 1939** (2026-11-25, the owner's reinstall log): a disc read that failed for want of the ripper is remembered.
    # **1939 -> 1942** (2026-11-25, TASKS R245, the owner's log: a disc read must not start beside Set up drive's check): `_start_disc_info` asks first.
    # **1942 -> 1943** (2026-12-03, TASKS R206): `_on_disc_info_ready` hands the probe's `DiscInfo` to `_remember_disc_facts`, so the no-match offer can propose the disc's CD-TEXT; the logic is in `ui/main_window_disc_facts.py`.
    # +6 2026-12-03: the DriveReportMixin base and Help's Report this drive action (R137)
    # **-> 1949** (2026-12-03): R137's +6 and R206's +1 together, merged.
    # **1942 -> 1945** (2026-12-03, TASKS R201-R203): the `derived_extras_done` signal and its connection.
    # **1945 -> 1967** (2026-12-03, TASKS R205): Tools → Unsure positions… and `open_unsure_positions`, which opens the dialog on the last rip's report; the dialog is `unsure_positions_dialog.py`, the list `unsure_positions.py`.
    # **-> 1974** (2026-12-03): the round 44 branches' changes to this module, merged.
    # **1974 -> 1978** (2026-12-04, TASKS R263): `WorkTimeMixin` joins the window and its registry is made in `__init__`.
    # R264 (2026-12-04) 1974 -> 1977: an ellipsis means a window that asks, and never ends a sentence
    # **1974 -> 1971** (2026-12-04, TASKS R262): down: Tools → Advanced → Run test script… left.
    # **-> 1972** (2026-12-04, r45-buttons merged with the session branch): R262's changes and R261/R264's together.
    # **-> 1976** (2026-12-04, r45-eta merged with the session branch at b4934f92): R263's changes and R261/R262/R264's together.
    # **1976 -> 1986** (2026-12-05, TASKS R207): `FindReleaseMixin` in the class list, Rip → Find the release by hand… (also shown in the album menu, and locked during a rip), the closing window closing an open search, and `_on_mb_release_detail` asking whether a hand pick stands; the logic is `ui/main_window_find_release.py`, the window `ui/find_release_dialog.py`.
    # R270 (2026-12-05) 1976 -> 2004: every bundle in the one folder of files to send, named for what it is
    # Merged 2026-12-05: R270 and R207 both grew it; the real count after the merge.
    # **-> 2042** (2026-12-07): r45-checkrip merged; R204's Tools → Check an old rip… entry, `open_old_rip_check` (deleted on close) and the close that stops its worker (1976 -> 2004 on its branch) beside the above.
    # (r45-resetup) Merged 2026-12-07 with TASKS R310 (the drive review): the real count after the merge
    # **1976 -> 1980** (2026-12-05): the rip-on-insert mixin in the class list, its hook after a release is applied, and closeEvent cancelling a pending countdown (TASKS R214).
    # Merged 2026-12-07 (r45-quickwins with main): both branches grew it; the real count after the merge.
    # Merged 2026-12-07 on r45-batch (r45-resetup, r45-quickwins and r45-outputs on round 44's close): the real count after the merge, 2042 -> 2056.
    # 2127 -> 2131 (2026-12-28, TASKS R508: where the app's logs and their copies are, asked of `log_copies` or said in its one place.)
    # 2131 -> 2137 (a test cut short gets its file to send, TASKS R510)
    # 2137 -> 2139 (Force stop says what it can cost, TASKS R511)
    # 2139 -> 2140 (2026-12-28, TASKS R517 to R520: a move that keeps one whole copy is asked to stop, setup says up to twenty minutes from one place, and a button's height)
    # 2140 -> 2146 (2026-12-29 (TASKS R532, issue #738: a disc scan ends when the drive stops answering, not at 300 s))
    # 2146 -> 2132 (2026-12-29, R532's review: the second look is not a scan, main_window_disc_text.py)
    # 2132 -> 2139 (R532: what else goes on during the second look)
    "ui/main_window.py": 2139,  # 2026-12-28 (TASKS R489, R495, R496): lowered; what a close stops, and the question about it, are `main_window_closing.py`.  # 2026-12-27 (TASKS R462): +2, why the shortcut fallback is not a warning.  # 2026-12-27 (TASKS R455): +6, the signal that says a step's answer has landed, its slot and its count.  # 2026-12-27 (TASKS R427): +5, `CoverAgainMixin` in the class list and its stop in closeEvent.  # 2026-12-27 (TASKS R428, the drive is asked about its tray on a thread): +16, the reader, its signal, the retry's wait and its timer, and their stop at close.  # 2026-12-26 (TASKS R446): +4, the menu item Clean up old files.  # 2026-12-24 (TASKS R430, an unlisted disc is named after the titles you type): -3, one re-export gone.  # 2026-12-24 (TASKS R418, a drive that goes away): +18, `DriveGoneMixin` in the class list and its import, the signal, the presence probe and watch set beside the disc's, and the call on a drive change. The logic is `ui/main_window_drive_gone.py`.  # 2026-12-24 (TASKS R425): +3, the event that ends a cover fetch's wait, set in `closeEvent`.  # 2026-12-23 (TASKS R409, one attribute set): +1.  # 2026-12-21 (TASKS R400): +1, a new disc scan closes the unknown-album offer an older scan left open, the line beside the picker's close.  # 2026-12-20 (TASKS R398): +2, the quit question says which request it answers (a close from outside, or File → Quit), so a scripted run records a declined request as one.  # 2026-12-16 (TASKS R49, Stop this track on cyanrip .39's --stop-track-file): +3, StopTrackMixin in the bases and the button's signal connected beside Cancel's.  # 2026-12-16, TASKS R377: 2109 -> 2112, the post-cancel rescue's record name and stop event set in `__init__`. 2026-12-16, TASKS R352: 2106 -> 2109, the `lyrics_done` signal and its connection. 2026-12-14 (merge of 0.7.137's cover and tags work): both, the real count after the merge. 2026-12-14: 2066 -> 2069, R351: TagViewMixin and its init. 2026-12-14: 2060 -> 2066, R350: CoverPreviewMixin, its init, and its refresh where the release or the chosen file changes. 2026-12-14 (merge of 0.7.137's harness and menus work): both, the real count after the merge. 2026-12-14 (R348): 2060 -> 2087, the menus in KDE's order with one home each, and `_show_single_window` (reading windows modeless, one of each). R254 (2026-12-14): +10, `KernelLinkMixin` in the class list and its import, the `kernel_link_checked` signal, and the `_kernel_link_thread` slot the launcher stores its daemon in and its connection. R311 (2026-12-08) 2056 -> 2060: the drive list's arrival opens Set up drive for the first-run Yes
    # **589 -> 686 (2026-09-21).** The floor check and its bounded deferral: a
    # dependency report that arrives inside another dialog's nested event loop
    # must wait rather than stack, and must not be dropped while it waits. Most
    # of the growth is the comment explaining the launch-time race, which is the
    # part a reader needs and the part a reviewer would otherwise have to
    # reconstruct from two other files.
    # **693 -> 722** (2026-09-24, #36): `_recheck_dependencies_for` and telling its listeners when the check lands.
    # **722 -> 723** (2026-09-24, the sweep that retired the old ripper's name): comments now name the old ripper by its role rather than its name, which reflowed a few lines.
    # **723 -> 758** (2026-09-28, Check dependencies "seems to freeze, not respond, or give
    # no error"): the summary popup of a check that stopped part-way leads with "Check
    # incomplete", names what it did not check and why, and is titled so; and the
    # "Everything required is installed" offer is refused to it. Both belong beside the
    # summary they change. The wording itself is `deps.manager.describe_unchecked`.
    # **758 -> 935** (2026-09-28, the same report): the window half of the other three
    # fixes — say a check is running, answer a second click (and upgrade a silent check to
    # show its summary) instead of dropping it, tell the user when a result waited for
    # another dialog or was given up on, and a backstop that speaks if a check overruns its
    # own deadline. Every SENTENCE is in `ui/dependency_check_status.py` (pure, tested
    # without a window); what stays is wiring that must be on the window, beside the check
    # lifecycle it reports on.
    # 935 -> 934 on 2026-09-28 (down: the import in, and the function-local
    # `QMessageBox` import it no longer needs out): every stock message box goes through `ui/message_boxes.py`, so its text is shown as written (PlainText) and never read as markup.
    # 934 -> 962 on 2026-09-28 (code review R8): the dependency sentence moves from a temporary status-bar message, which opening any menu wiped, to a status-bar label built here beside the one method that writes it; a silent check now replaces a sentence already on screen (it no longer vanishes on its own), which retires the overdue-only flag.
    # **962 -> 965** (2026-10-26, peer review 2.6): its value tooltips / progress dialog go through `ui/plain_text.py` so outside text is never read as markup; the wrapping sits at each call it guards.
    # **965 -> 969** (2026-10-27, external review item 3.4): the status-bar clock is made explicitly local, with why it is local (ruff DTZ005).
    # **969 -> 1058** (2026-11-03, TASKS R96, the launch dependency report): the launch-only marker (`_dep_check_is_launch`, set by `app.main` alone, because About's Check again and the re-check after host setup are silent too), the check generation that lets a newer check drop a held report, and the hold itself: the launch report also waits while another window of ours is in use, and a report of a missing REQUIRED tool is never given up on the 30 s clock. It lives in the deferral it extends, beside the reasons each wait exists.
    # **1058 -> 1084** (2026-11-17, UX review of 0.7.127), W2: the launch summary counts in words ("2 installed, 1 needs attention") and lists the Python packages that ship inside Platterpus under their own "Bundled components" line.
    # **1184 -> 1225** (2026-11-17, follow-up to UX review F1: No holds on later launches): `_setup_is_the_users_call` also covers the launch check after a saved No and before the first-run question is asked; `_setup_tools_found` clears the saved No when a complete check finds the tools.
    # **merged 1251** (2026-11-17): both UX-review branches grew this file; the count is the merged file's `wc -l`.
    # **1251 -> 1258** (2026-11-17, UX review of 0.7.127, TASKS R182), E3: `_setup_notice_shown`, which the empty-state line asks before it shows, and a re-decision of that line when the setup strip comes or goes, so the two never say one thing twice.
    "ui/main_window_deps.py": 1243,  # 2026-12-14 (R348): 1241 -> 1243, a landed check refreshes an open About. 2026-12-14 (R348): 1265 -> 1241, down: no Setup & Updates line to keep in step. 2026-12-09: 1261 -> 1265, R304: the crashed-check box ends with the next step. **1058 -> 1184** (2026-11-17, UX review of 0.7.127 F1/F2/F4: answering No to the first-run setup question means no): a silent report the first-run answer covers sets its setup-wizard tools aside and shows the in-window notice instead of the wizard; the notice is hidden once a complete check finds them; and a wizard closed without running is summarised as "Not installed yet", not as an install failure.  # 692 -> 693 (2026-09-23): two dead menu paths corrected;  # +6: the write-through that puts a finished dependency probe where the Diagnostics dialog can read it,; +3 2026-12-05: a landed dependency check re-compares the drive's setup (R310)
    # **555 -> 561** (2026-09-24, #37 one home per setting): the wizard's Apply tick-box is wired, and a saved offset refreshes an open Setup & Updates.
    # **561 -> 543** (2026-09-24, the sweep that retired the old ripper's name): down: the old ripper's config reader, kill pattern or reference line was removed.
    # 543 -> 549 on 2026-09-25: an insert resets the old disc's identity before scanning (a probe glitch skipped the removal).
    # 549 -> 574 on 2026-09-28: the media poll logs the drive's raw status on change and names it (and any unreadable checks bridged) in the insert/remove lines; the rig lost an insertion and the log could not say what the drive had reported. The poll is the only reader of the watcher, so the lines live beside it.
    # 574 -> 651 on 2026-09-28: the window side of the bounded automatic retry of a failed disc read. The policy, its state and every branch are in the new pure `disc_probe_retry.py`; what stays here is reading the facts it asks for (`_disc_retry_conditions`) and applying its decision, beside the media poll that is the other half of "the disc gets read without the user".
    # 651 -> 655 on 2026-09-28: the poll puts "reading disc…" up on an insertion and the no-disc line on a removal, where both left only dashes.
    # 655 -> 656 on 2026-09-28 (+1, the import: every stock message box goes through `ui/message_boxes.py`, so its text is shown as written (PlainText) and never read as markup).
    # 656 -> 658 on 2026-09-28 (code review R0): the insertion comment says a scan that read the disc tells the watcher, so an eject after it is a removal.
    # 658 -> 668 on 2026-09-28 (code review R9): a disc removal ends the read a pending automatic retry was for, so its timer cannot replace the no-disc line with an error about the disc that left.
    # **668 -> 670** (2026-10-05): the disc-removal reset keeps the drive rows (2026-10-04 rig runs).
    # **670 -> 742** (2026-10-05): `_read_rate_for_current_drive` and `_learn_read_rate`: the drive's own measured speed (else the rig's for its model) goes to the rip, and each finished first pass folds into the profile (operator's request for an overall rip estimate, 2026-10-05).
    # **742 -> 752** (2026-10-26, run A on 0.7.112, the drive flicker): the media poll handles the watcher's new RETURNED event and parks the disc before a believed removal clears it. The poll is the watcher's only reader; the handler itself is in `ui/main_window_disc_return.py`.
    # **752 -> 760** (2026-11-03, TASKS R109): `_record_drive_fact` builds from the existing profile so `read_rate` survives a drive sighting, with the comment that says why.
    # **760 -> 768** (2026-11-03, TASKS R63): `_learn_read_rate` logs how many tracks it left out of the drive's speed for paranoia skips; the rule is `read_rate.struggled`.
    # **768 -> 784** (2026-11-03, review B9): `_drive_being_freed`: the media poll and a retry's check never open the drive while a force-stop thread runs, so a device-wide `fuser -k` cannot signal this app.
    # **784 -> 853** (2026-11-05, the rig's in-container cyanrip left reading after a cancel): when freeing a cancelled probe's drive is safe (`_drive_free_refusal`: not under a rip, a pending rescue, a ui-script ripper call or a stop already running) and the two callers, beside the drive logic they belong to.
    # **853 -> 881** (2026-11-12, TASKS R53, the cache check once per drive): the wizard's entry hands it the drive's verdict state, the disc and whether the drive is busy, and holds it while open; the ledger writer stamps the firmware beside a verdict. The window half of the feature is its own mixin, `main_window_cache_check.py`.
    # **853 -> 982** (2026-11-13, each drive rips at its own read offset, the owner's rule of 2026-11-12): `_selected_drive_offset`, the window's one answer to which offset the next rip on the selected drive applies, and `_move_global_offset_once`; `_set_read_offset_override` saves into the selected drive's profile and refuses with no drive selected. The pure rule and the move itself went to `offset_config.py` (`offset_for_drive`, `plan_global_offset_move`, `move_global_offset`); what is here is the window's wiring to them and its reasons.
    # Both changes merged 2026-11-13: measured 1009 lines after the merge.
    # **1013 -> 1033** (2026-11-17, UX review of 0.7.127, TASKS R182), E3: the empty-state line is built where an empty drive listing first lands (`_on_drives_unavailable`), and `_sync_no_drive_notice`; the line itself is `ui/no_drive_notice.py`.
    # **1034 -> 1050** (2026-11-25, TASKS R248, the owner after reinstalling: say when there is nothing to redo): `_selected_drive_setup_facts`, the one reader Setup & Updates' drive line and `expect-installed drive` both ask.
    # **1050 -> 1053** (2026-11-25, TASKS R245, the owner's log: a disc read must not start beside Set up drive's check): the dialog's release is wired, and a close reads a held-back disc.
    # **1053 -> 1059** (2026-11-25, TASKS R150, PLANNING KDD-50: Set up drive measures the offset with cyanrip's `-f`): the dialog is told whether the drive has an offset from anywhere.
    # **1112 -> 1115** (2026-12-05): the media watcher's insertion arms rip on insert for the read it started (TASKS R214).
    # (r45-quickwins) +4 2026-11-13: the first-run offer says what setup does (R150); +1 2026-11-25: hands the dialog `drive_busy_now`; +48 2026-12-03: the setup result's declarations, cache probe and offset disc reach the ledger, and the window is told what the drive keeps (R152, R163, R250); R264 (2026-12-04) 1107 -> 1110: one title for each situation a message box reports; R264 (2026-12-04) 1110 -> 1112: an ellipsis means a window that asks, and never ends a sentence
    # Merged 2026-12-07 on r45-batch (r45-resetup, r45-quickwins and r45-outputs on round 44's close): the real count after the merge, 1159 -> 1162.
    # 2026-12-24 (TASKS R322, what a drive does when asked for C2): +36.
    # **1164 -> 1174** (2026-12-27, TASKS R456): a disc read again by the ladder teaches no reading speed.
    # 1183 -> 1193 (R532: what else goes on during the second look)
    "ui/main_window_drive.py": 1193,  # 2026-12-28 (TASKS R457): +5, whether that check is due, its answer kept and shown (`main_window_drive_speed.py`).  # 2026-12-28 (TASKS R499): +4, the two writers behind Set up drive ask first whether it is still that drive; the rule is in `main_window_selected_drive.py`.  # 2026-12-27 (TASKS R428, the drive is asked about its tray on a thread): lowered: the poll moved to main_window_tray_poll.py; the retry asks on a thread.  # 2026-12-24 (TASKS R418, a drive that goes away): +10, the media poll starts a look when it cannot read the drive, and does not open one known to be away.  # 2026-12-21 (TASKS R399): +4, the first-run offer names Set up drive's disc search and its button, read from the dialog, beside typing the offset in.  # 2026-12-14 (R348): 1170 -> 1169, the menu bar's redesign. +8 2026-12-14 (R345): Set up drive is told the saved offset and, after a search, what the drive keeps and whether it is confirmed. +4 2026-11-13: the first-run offer says what setup does (R150); +1 2026-11-25: hands the dialog `drive_busy_now`; +48 2026-12-03: the setup result's declarations, cache probe and offset disc reach the ledger, and the window is told what the drive keeps (R152, R163, R250); R264 (2026-12-04) 1107 -> 1110: one title for each situation a message box reports; R264 (2026-12-04) 1110 -> 1112: an ellipsis means a window that asks, and never ends a sentence; +43 2026-12-05: Set up drive opens as a drive review, without blocking when automatic; a review keeps the saved offset; a save stamps the profile (R310); +4 2026-12-05: an automatically opened Set up drive deletes itself when it closes (R310)
    # **508 -> 512** (2026-09-24): Accurip 450 is ONE frame, not a pressing. The status note's docstring said the audio was 'almost certainly correct'.
    # **512 -> 515** (2026-09-24, the sweep that retired the old ripper's name): comments now name the old ripper by its role rather than its name, which reflowed a few lines.
    # **515 -> 521** (2026-09-25, the property-test batches): `safe_path_segment` refuses `.`/`..` after the byte cap, and survives a lone surrogate.
    # +1 on 2026-09-26: the `Accurip 450` comment names both cyanrip wordings, `.16`'s and `.17`'s (round 27 lap 4), so it stays true of both.
    # **522 -> 568** (2026-09-27, maintainer ruling: two look-alike folders ask, they do not stand down): the resolver returns EVERY folder the rip could land in and follows a tie into each branch, "Rip to a new folder" is free only if free under all of them, and the ambiguous prompt's wording is a pure function here beside the resolver it describes.
    # 568 -> 574 on 2026-09-28: a tie between look-alike folders asks even when neither holds a rip, with a title and text that do not claim one (maintainer: "fix all").
    # 574 -> 578 on 2026-09-28 (review R4, R5): `known_album_folders` and `free_album_folder_templates` take the track template and the rip's metadata and delegate the prediction to the backend; the docstring says why the disc template was the wrong key.
    # 578 -> 585 on 2026-09-28 (review R3): an existing literal folder no longer ends the resolver's search, so an empty `a"b` cannot hide a full `a“b`; the docstring records the case, beside the loop it changes.
    # 585 -> 587 on 2026-09-28: a folder-less template's numbered folder is cyanrip's default one, written out (review Q5).
    # **587 -> 618** (2026-10-05): `fidelity_summary` says cancelled after a cancel that came after the read, and names a track with unverified paranoia skips (2026-10-04 rig run).
    # **618 -> 629** (2026-10-21, TASKS R13): the status line counts audio tracks only, with the verdict's key.
    # **618 -> 633** the 2026-10-21 known-fixes item 3: `fidelity_summary` reads health through `rip_health` and names an error line the ripper's zero count leaves out.
    # **-> 644** (2026-10-21): the entries above landed together on one branch.
    # **644 -> 652** (2026-10-26, `.27`, round 36 lap 7 S6): the status line names the files the ripper says are not written whole, by `written_whole.status_clause`.
    # **652 -> 653** (2026-11-03, TASKS R59 (b), run C of 2026-10-22): the health of the reads the album keeps, when every counted error was in a read the album replaced. The placement lives in `replaced_read_errors.py`; only the plumbing is here: `fidelity_summary` takes the placement.
    # **653 -> 681** (2026-11-03, TASKS R112, the Full run of that day): `fidelity_summary` asks `verdict.track_accuraterip_contradiction` and counts a contradicted track not clean, with a branch that names it. The sentence is `track_proof.contradicted_tracks_sentence`, shared with the self-check.
    # **681 -> 685** (2026-11-03, TASKS R113): the status line counts a one-track rip in English ("1 of 1 track", "AccurateRip: 1 of 1 verified").
    # **685 -> 684** (2026-11-03, TASKS R112, review A1/A2/B1 of that day's Full run: one verdict for a track AccurateRip contradicts, on every surface): the status line takes its sentence from `verdict.accuraterip_contradictions` (lowered: one line fewer).
    # **684 -> 714** (2026-11-17, UX review V1): `fidelity_summary` takes the banner's `verdict_level` and leads the line through `finish_wording.finished_line` ("⚠ Finished — 2 tracks need attention", "✓ Finished" only over a verified rip), applied once to the whole line so every clause counts against "clean".
    # **714 -> 765** (2026-11-23, R179/R181 follow-ups): the status line names the Live log tab (`finish_wording.LIVE_LOG_TAB`), not a "Rip log tab" that never existed; `fidelity_summary(repaired=)` names a CTDB-repaired, freshly verified track as repaired rather than WRONG and needing attention, from `reconciled_verdict.repaired_tracks`, the reconciled line's own source; and `FinishedLine`, what the line was built from. Beside the function it feeds.
    # 720 -> 733 (2026-12-29 (TASKS R528, a doubted track's place is settled only where CTDB has it in line with the disc's other tracks): each surface asks `track_place`.)
    # 733 -> 739 (2026-12-29 (TASKS R532, issue #738: a disc scan ends when the drive stops answering, not at 300 s))
    "ui/main_window_helpers.py": 739,  # 2026-12-28 (TASKS R88, cyanrip's own cut of a long name): +17, the overwrite guard looks in the folder of either kind of ripper.  # 2026-12-24 (TASKS R431, the *Disc template* that no rip read is gone): -7.  # 2026-12-24 (TASKS R430, an unlisted disc is named after the titles you type): -72, `safe_path_segment` and `unique_album_title` are gone; an unlisted disc takes the listed one's own folder prediction.  # TASKS R49 (2026-12-16): +10, `fidelity_summary` names the tracks unreadable on this drive (the clause is `unreadable_words.status_clause`) and `FinishedLine` keeps them for the rebuild after a repair. R264 (2026-12-04) 765 -> 772: one title for each situation a message box reports
    # **1212 -> 1283 on 2026-09-08.** A precondition abort packed a
    # multi-hundred-megabyte archive and put up a folder prompt for a run that
    # touched no drive. The growth is the guard, the dialog that states the fix
    # instead of offering a folder, and the paragraphs recording why the
    # predicate errs toward BUILDING the archive — suppressing one that had
    # evidence costs an overnight disc pass. It belongs beside the bundle launch
    # it gates; the decision and the launch in separate files is how a guard
    # stops being read as part of the path it guards.
    # **1283 -> 1297 on 2026-09-18**: the suppression check keyed on the pair, with the measurement that in-place updates land on the byte-identical path.
    # **1297 -> 1423 (2026-09-21).** Two additions: `run_setup_wizard`, the one
    # chokepoint through which every `HostSetupDialog` now opens (the fix for two
    # concurrent installs into one container), and `open_setup_center`, which
    # opens the window that replaced six menu items. The queued split of this
    # file still stands and this is still not the commit for it: both additions
    # are about the dialogs this mixin already owns.
    # **1423 -> 1493 (2026-09-23)**: the user's settings are snapshotted when an
    # acceptance session is armed and restored on every exit, excluding the app's
    # own state. It lives here because every exit path it hooks is here.
    # **1493 -> 1509 (2026-09-24)**: the acceptance bundle's `SETTINGS.json`. It
    # is captured in the finish handler because that is the one point where both
    # snapshots exist — the user's, taken when the run was armed, and the run's,
    # which the restore overwrites a line later. The logic is in the pure
    # `user_settings.py`; what is here is the capture and the hand-off, and the
    # restore got shorter by delegating to the same module.
    # **1509 -> 1526 (2026-09-24)**: everything an acceptance run makes in ONE
    # session folder (maintainer: *"stop polluting my home folder, keep this all
    # contained to 1 folder"*). Pointing the rips at the session folder
    # for the run, handing the runner its folder, and reading the album roots
    # before the restore.
    # **1526 -> 1589** (2026-09-24): the run-size chooser, asked before anything starts, and its plumbing into the session.
    # **1589 -> 1602** (2026-09-24, #36): the bundle's `COMPONENTS.json` and the run size in its facts.
    # **1602 -> 1607** (2026-09-24, #37 one home per setting): Setup & Updates and the console are handed the window's single-setting writer and Diagnose drive access….
    # **1607 -> 1624** (2026-09-26, the maintainer's quick run): the end-of-run headline asks `RunReport.ok`, so a quick run's size-declined sections do not read as a stopped run.
    # **1624 -> 1626** (2026-09-28): opening Setup & Updates during a dependency check shows it running, not the last result.
    # 1626 -> 1627 on 2026-09-28 (+1, the import: every stock message box goes through `ui/message_boxes.py`, so its text is shown as written (PlainText) and never read as markup).
    # **1627 -> 1690 (2026-09-30)**: the acceptance session holds the screen awake beside the sleep lock (`platterpus.screen_inhibit`), after round 29's three screenshot failures found every window unexposed; the wiring sits beside the sleep lock's because it shares its lifecycle: started with it, released on every path that releases it, and recorded in the same facts.
    # **1690 -> 1689** (2026-09-30, the unsafe verbs removed on the maintainer's ruling): lowered: the console is no longer handed `allow_unsafe`.
    # **1689 -> 1763** (2026-10-05, the same run): `_acceptance_rip_at_end` keeps the session armed until a rip still reading has stopped, bounded, and puts what it found in the bundle's facts, so settings are not restored under a rip and no bundle is packed around a log still being written.
    # **1763 -> 1769** (2026-10-05, the fork's reading of our 2026-10-04 runs: no `-j` record in any bundle): the pack asks `session_diagnostics_records` for the rips' records and hands them to `finish_session`; the scan itself lives in `test_session`.
    # **1769 -> 1788** (2026-10-06, KDD-41 C4): the closing dialog counts steps this equipment cannot run, so "PASSED — all N" can no longer stand over an `unreachable` step; one branch beside the run headline's others.
    # **1788 -> 1814** (2026-10-06, KDD-41 C4 (b), the unknown-disc acceptance script): `run_acceptance_session` takes the script to run, and the new action's slot runs the unknown-disc script with no size question; the session is the same job for both.
    # **1814 -> 1816** (2026-10-07, KDD-42 W6): the first-run setup question names Help → Getting started, the offer W6 asks for, without a fourth launch-time modal.
    # **1816 -> 1875** (2026-10-26, run B): `_acceptance_post_rip_at_end` waits, bounded, for the last rip's post-rip checks before the session restores settings and packs, and the bundle's facts say what it waited for or what was still running; beside `_acceptance_rip_at_end`, the same shape one step earlier.
    # **1875 -> 1910** (2026-11-03, TASKS R106): the settings restore logs each field with the run's value and the user's, the bundle's facts carry the same list and the Overread state, and when Overread comes back on both closing dialogs and the log say so. The pure halves (`RestoredSetting`, `restored_settings`, `overread_restored`, the note) are in `user_settings.py`; what stays here is the restore itself and the two dialogs it feeds.
    # **1910 -> 1930** (2026-11-03, TASKS R96): the first-run offers wait for the main window through `hold_until_free`, the unattended check asked again where they open; the offers themselves moved into `_make_first_run_offers` beside the gate that schedules them.
    # **1930 -> 1935** (2026-11-03, review B8): the closing message names the `ripbundles` folder (each rip's own bundle, for its Send button) and says the one file carries the same.
    # **1935 -> 1936** (2026-11-13, each drive rips at its own read offset, the owner's rule of 2026-11-12): Setup & Updates is handed `_selected_drive_offset` as its offset reader.
    # **1936 -> 1978** (2026-11-17, UX review of 0.7.127 F1/F2/F4: answering No to the first-run setup question means no): the question is titled apart from the wizard, records its answer for the held launch report and, after No, shows the in-window notice; a finished setup run is counted and drops an automatic cyanrip offer worked out before it.
    # **1978 -> 2008** (2026-11-17, follow-up to UX review F1: No holds on later launches): No is saved; a ready setup run forgets it; `_first_run_question_pending` says the question is still to come, so a launch report that lands first leaves the wizard to it.
    # **2008 -> 2020** (2026-11-23, TASKS R188): `run_acceptance_session` takes the chosen test (its file or its text, its name and blocks) and hands the name to the console; the two old menu slots went. The screen's opener is `main_window_run_tests.py`, not here.
    # **2018 -> 2030** (2026-11-25, the owner's reinstall log): setup reads that disc again once the ripper is installed.
    # **2030 -> 2039** (2026-11-25, TASKS R248, the owner after reinstalling: say when there is nothing to redo): `open_setup_center` hands the dialog its two standing readers.
    # **2039 -> 2053** (2026-12-03, TASKS R258): the session reads the stopped `cyanrip` steps' drives off its runner and its bundle daemon waits for them before packing (`reader_release.await_readers_before_packing`), beside the bundle it delays.
    # **2053 -> 2065** (2026-12-04, TASKS R263): the size question gives each size's worked-out length (`run_sizes.choices`) instead of a typed one.
    # R264 (2026-12-04) 2053 -> 2063: one title for each situation a message box reports; R264 (2026-12-04) 2063 -> 2078: add app shortcut asks first, so it is a normal-size button
    # **2053 -> 2011** (2026-12-04, TASKS R262): down: the unreachable run-size question left.
    # **2011 -> 2012** (2026-12-04, TASKS R262): the console is handed the session start for its Run.
    # **2012 -> 2011** (2026-12-04, TASKS R262): down: Check for cyanrip updates left Setup & Updates.
    # **-> 2036** (2026-12-04, r45-buttons merged with the session branch): R262's changes and R261/R264's together.
    # **-> 2036** (2026-12-04, r45-eta merged with the session branch at b4934f92): R263's changes and R261/R262/R264's together.
    # 2274 -> 2275 (2026-12-28, TASKS R508: where the app's logs and their copies are, asked of `log_copies` or said in its one place.)
    # 2275 -> 2290 (a test cut short gets its file to send, TASKS R510)
    "ui/main_window_provision.py": 2290,  # 2026-12-28 (TASKS R165): +2, the closing box and the manifest name the failed sections a release must pass.  # 2026-12-28 (TASKS R489, R495, R497): +6, so does the close after an uninstall.  # 2026-12-26 (TASKS R446): +30, the window's opener and why it does not open while a rip or a test runs.  # 2026-12-26 (TASKS R436): +12, a folder that left mid-run is packed from where it is, and the transcript's folder is made before it is written.  # 2026-12-23 (TASKS R409, a finished run waits for a cancelled rip's drive check before it packs): +52.  # TASKS R363 (2026-12-16): +8, the session's records are gathered from the one list both bundle paths build from (`run_bundle_records.gather`, on the GUI thread, where the windows record now is read too) in place of the hand-written embedded texts. TASKS R361 (2026-12-16): +10, the session bundle carries WINDOWS-TO-FRONT.txt too, and the import. 2026-12-14 (merge of 0.7.137's harness and menus work): both, the real count after the merge. 2026-12-14 (R348): 2186 -> 2148, down: Setup & Updates' opener replaced by About's status rows. R355 (2026-12-14): +10, the run's own count of its rips handed to the session's bundle. 2026-12-09: 2169 -> 2186, R295: the nothing-to-send box names the kept session folder and how to send it by hand. 2026-12-09: 2127 -> 2169, R305: every run message names the chosen test (run_words lives in uiscript/chosen_test.py). R311 (2026-12-08) 2063 -> 2127: one first-run question for both setups; its Yes opens Set up drive after setup (held, then waits for a drive). R270 (2026-12-05) 2052 -> 2063: every closing line names the one folder of files to send; the nothing-to-send dialog points nowhere else
    # **4225 -> 4267 on 2026-09-10** (log-verification race, above):
    # `parse_rip_log_from_disk` extracted from the finish handler so the
    # acceptance script's log graders can read the artifact through the SAME
    # parse rather than a second one, plus the `abandon_log_wait()` release
    # in the shutdown path. The extraction is net-neutral in code and pays
    # for itself in the docstring; a copy of that parse in the ui-script
    # layer would have been the drift this file exists to prevent.
    # **4267 -> 4458 on 2026-09-15**: the post-rip supersede work — `emit_if_current`
    # (gating the emit rather than the work), `_seal_superseded_post_rip_work`, and
    # the settings/gates snapshot helpers. This is the THIRD raise of this file in a
    # month and the row in `TASKS.md` for splitting the post-rip chain out of the
    # window stands; it is not done here because a hardware re-run is waiting on
    # this fix, and a structural move under a release is how a correct fix ships
    # broken. The code is the smallest form of the fix, not a resting place.
    # **4458 -> 4480 on 2026-09-15 (same day, second raise, FOURTH this month)**:
    # twenty-two lines, and all of them are the comment on why the report flush
    # is unconditional — the 655 ms measured against the 750 ms debounce, and the
    # reasoning that a check which has just FINISHED is the one at risk, not one
    # still in flight. That comment is the whole defence against the early return
    # being put back by someone who reads the guard as an optimisation; a shorter
    # note would lose the number, which is the part that convinces.
    #
    # **The ratchet is doing its job and the answer is not another raise.** The
    # `TASKS.md` row for extracting the post-rip chain stands, and this run is
    # more evidence for it: both defects found on 2026-09-15 live in the seam
    # between "the current rip" and "the album that just finished", which is
    # exactly what a `PostRipChain` owning its own `(rip_dir, rip_log, settings,
    # report handle)` would make impossible to get wrong.
    #
    # **4480 -> 4678 on 2026-09-15 (+198), and the honest reading is that the
    # refactor above did NOT relieve this file.** The paragraph directly above
    # predicted the fix — *"a `PostRipChain` owning its own `(rip_dir, rip_log,
    # settings, report handle)`"* — and `ui/post_rip_record.py` is that object:
    # 24 per-album facts left the window for a 184-line module that owns them.
    # What stayed, and what grew, is the *routing*: opening a record at Start,
    # filling it at finish, looking one up by generation, writing a report from
    # one rather than from `self`, and the guard that refuses a late write into a
    # folder a newer rip has claimed. So the STATE moved and the PLUMBING did
    # not, which is half the job — and saying so here matters more than the
    # number, because a raise recorded as a win is how the next reader concludes
    # the extraction is done. It is not: the `TASKS.md` row stands, and what it
    # now asks for is narrower and more tractable than before — move the post-rip
    # CHAIN (the five-step daemon and the six launchers) out beside the record it
    # already populates.
    # **4678 -> 4696 (2026-09-21).** The bundle stamp no longer predicts the flush
    # it is about to perform; the outcome is appended from the `else:` branch so a
    # failed flush can never be reported as a successful one. Found by the fork in
    # our own evidence bundle — the stamp read twelve seconds before the
    # `generated_at` of the report it bundles.
    # **4696 -> 4710 (2026-09-24, the 0.6.55 acceptance bundle)**: the gates read the rip's
    # own outcome, and a rip's own bundle goes to the session folder while one runs.
    # **4710 -> 4717** (2026-09-24, #36): the rip report records when its dependency versions were measured.
    # **4717 -> 4715** (2026-09-24, the sweep that retired the old ripper's name): down: the old ripper's config reader, kill pattern or reference line was removed.
    # 4715 -> 4730 on 2026-09-25: _release_detail_for, the one check both the rip start and the report use.
    # **4730 -> 4739** (2026-09-25, D14: control characters in the tag-only fields are replaced, and the report says so): the finish record carries the fixes.
    # **4739 -> 4751** (2026-09-25, D16, KDD-38: metadata may not forge a log signature): the finish path records the rewritten lines after writing the log, so recording them can never cost the log.
    # **4751 -> 4760** (2026-09-27, TASKS the `-j` rows): the bundle snapshot names the rip's `-j` records, read from the worker at arming time, and the launcher hands them to the bundle. Where the records are and how they are named is `diagnostics_record.py`.
    # **4760 -> 4795** (2026-09-27, the same ruling): `_confirm_known_overwrite` asks when several look-alike folders could be the target, names them all, logs them, and withholds Replace, with the reason and the `None is None` dismissal trap stated where the branch is.
    # 4795 -> 4802 on 2026-09-28: a tie between look-alike folders asks even when neither holds a rip, with a title and text that do not claim one (maintainer: "fix all").
    # 4802 -> 4803 on 2026-09-28 (+1, the import: every stock message box goes through `ui/message_boxes.py`, so its text is shown as written (PlainText) and never read as markup).
    # 4803 -> 4820 on 2026-09-28 (review R4, R5): `_rip_metadata_for`, the one metadata snapshot the rip and the overwrite guard both read, and the guard saying so when a folder-less template leaves it nothing to check.
    # 4820 -> 4830 on 2026-09-28: the overwrite guard decides on folders that exist, and does not promise an overwrite of a look-alike (review Q4).
    # **4830 -> 4852** (2026-09-28, the Full run's track 3): two auto-fix sentences, one per reason a re-read is kept, since a read kept on AccurateRip's word may not have read consistently; and the unstable-track warning names the read the album keeps.
    # **4852 -> 4861** (2026-09-28, the 2026-09-28 Full run's five 2-of-14 rips that said "not in CTDB"): `_start_ctdb_verify` hands the worker the rip's parsed log and the probe's track count, read at launch on the GUI thread, because the daemon runs later.
    # 4861 -> 4867 on 2026-09-28 (the round-28 Full run): the debug block is built from ONE buffer snapshot, so the count in its scope is the count in its marker.
    # **4867 -> 4868** (2026-09-28, round 29 lap 1 S37-S39: the fork's proposed repeat-limit wording, `Done; (repeat limit of %i reads reached; at most %i reads agreed)`): the `failure_hint` comment names both wordings.
    # **4867 -> 4882** (2026-09-30, the fork's round 30 lap 5 S17, our operator's option B): `_stop_rip_on_shutdown` hands the reader stop to `exit_work` instead of blocking the GUI thread for the grace, reading the two values the helper needs on the GUI thread first; the docstring says why the old sanctioned block ended. The job itself went to the new `exit_work.py`.
    # **4882 -> 4893** (2026-10-05): the finish handler passes the cancel to `fidelity_summary`, and `exit_audit_device()` names the drive for the exit check (2026-10-04 rig run; operator, 2026-10-05).
    # **4893 -> 4903** (2026-10-05): the post-cancel rescue says, while the rip is still running, that a slow disc can take a minute or two to stop, where the status kept promising a 5 s force-stop (the 2026-10-04 run's 54 s read).
    # **4903 -> 4907** (2026-10-05): the launcher records each check in `PostRipRecord.launched`, and `_gates_for` hands that ledger to the report (the 2026-10-04 section I report).
    # **4907 -> 4919** (2026-10-05): the start path hands the worker the drive's reading speed, and the elapsed line records the estimate beside the actual (2026-10-05).
    # **4919 -> 4952** (2026-10-05, TASKS.md, *Found while integrating*, item 1): `_merge_shipped_track` moves the agreement count with the verdict it describes (the re-rip's, or nothing, never the first pass's under the re-rip's verdict), and the finish handler captures the worker's `reread_agreements`. The merge rule lives here.
    # **4952 -> 4977** (2026-10-05, the fork's round 30 lap 9 S28): the rescue and the shutdown stop read the worker's `stop_signal_reach()` where they fire and hand it over, and the rescue's docstring says why (a native cyanrip IS what the cancel signalled).
    # **4977 -> 4998** (2026-10-06, ruling C1, KDD-41): the outcome snapshot carries the securing pass's exit, a failed rip's status line names each pass's exit when a securing pass followed it, and the bundle facts say `album pass exit ok` / `securing pass exit`. The phrasing is `rip_pass_exit.py`'s.
    # **4998 -> 5003** (2026-10-06, W6): the outcome snapshot takes the worker's `ripper_ending`, and the status line adds what cyanrip's own record says (`ripper_ending.status_suffix`, where the wording lives).
    # **5003 -> 5006** (2026-10-07): the D16 warning and comment name EAC's first-line phrase beside its signature.
    # **5006 -> 4932** (2026-10-07, the inert Re-compress FLACs setting removed on the maintainer's ruling): lowered: the post-rip re-compress step, its gate inputs and its `_on_flac_recompressed` slot.
    # **4932 -> 4941** (2026-10-14, TASKS R9): the worker's `securing_pass_record` handed to `build_outcome`, and the rip bundle's `securing pass -j record` fact.
    # **4958 -> 4967** (2026-10-14, integration): three branches raised this separately on the same base; merged, the module carries all of their changes, so the number is the sum of the growths each recorded above.
    # **4967 -> 4974** (2026-10-16, TASKS R20): `_last_disc` carries `isrc_provenance`, built by `isrc_provenance.report_block` from the worker's reading while the worker still exists, like the record's ending.
    # **4974 -> 4987** (2026-10-16, TASKS R20 part 2, round 35): what we passed and the argv, handed to the ISRC block.
    # **4987 -> 4996** (2026-10-19, P4): the auto-fix merge recounts the AccurateRip summary from the tracks it ships.
    # **4996 -> 5000** (2026-10-20, round 35, the fork's exit classes from release 36): the outcome snapshot passes the worker's album-pass build tag to `build_outcome`.
    # **5000 -> 5006** (2026-10-21, TASKS R44): `_last_disc` carries `error_positions`, built by `error_positions.report_block` from the same worker reading as `isrc_provenance`.
    # **5000 -> 5032** (2026-10-21, TASKS P2 #6, the owner's known-fixes item 11): `_announce_read_offset_check` puts the report's read-offset sentence in the results pane, and both report writes hand the writer the AccurateRip list. The check and its wording live in `read_offset_check.py`.
    # **-> 5038** (2026-10-21): the entries above landed together on one branch.
    # **5000 -> 5023** (2026-10-21, TASKS R7, the verified-read chase): `_merge_shipped_track` gives a chase read its own read count and no re-read verdict, so the EAC-layout log never pairs a single read as Test and Copy CRC; the merge rule lives here.
    # **5023 -> 5031** (2026-10-21, TASKS R7, same day): the merge moves the kept-read clause with the verdict it describes, never the first pass's under the re-rip's verdict.
    # **-> 5069** (2026-10-21): the entries above landed together on one branch.
    # **5000 -> 5035** (2026-10-21, the owner's known-fixes list item 5, TASKS P2 #5): `_record_post_rip_cut_short`, which seals the album's record and writes the report before the unattended quit, beside `_post_rip_steps_running` it reads; `_gates_for` and `_write_rip_report` pass the seal to the report. The seal itself is `PostRipRecord.seal_cut_short`.
    # **-> 5104** (2026-10-21): the entries above landed together on one branch.
    # **5104 -> 5107** (2026-10-26, run A on 0.7.112): `_start_rip_worker` puts the tags the rip was handed onto its post-rip record, where the acceptance graders read them; it is the one place the metadata is built for the rip.
    # **5104 -> 5117** (2026-10-26, the owner's EAC-parity plan of record, Appendix I defect 3): `_merge_shipped_track` takes the shipped read's own speed, elapsed time and paranoia counters, with no fallback to the superseded read's; the merge rule lives here.
    # **-> 5120** (2026-10-26): the entries above landed together on one branch.
    # **5120 -> 5127** (2026-10-26, the fork's round 36 lap 10 S11, TASKS R81): `_merge_shipped_track` carries the limit that stopped the reads with the verdict it describes.
    # **5127 -> 5160** (2026-10-26, TASKS R88, the owner's interim): `_rip_naming_for`, the snapshot the track table checks names against at Start, built from the same `_rip_metadata_for` the rip is handed; `_only_tracks_for_rip` is the selection both now read.
    # **5160 -> 5178** (2026-10-27, external review item 3.2): the GUI-thread check in `run_unknown_post_processing` is a raise of `OffGuiThreadWidgetRead` instead of an `assert` that `python -O` strips; the exception class sits beside the one method that raises it, with the reason it is not an assert.
    # **5178 -> 5203** (2026-11-03, TASKS R62, who cancelled a rip): `_on_rip_cancel(cause)` records and logs who, a hand-pressed Force stop is the user, the outcome and the EAC-layout log are told, and the bundle's facts say who; the words are `cancel_cause.py`'s.
    # **5178 -> 5200** (2026-11-03, TASKS R59 (b), run C of 2026-10-22): the health of the reads the album keeps, when every counted error was in a read the album replaced. The placement lives in `replaced_read_errors.py`; only the plumbing is here: `_replaced_reads_of`, handed to the status line and the EAC-layout log.
    # **5200 -> 5243** (2026-11-03, TASKS R51: the EAC-layout log is written before CTDB answers): `_rewrite_eac_log_with_ctdb`, called from `_on_ctdb_verified` before the report write; the inputs it renders from are `post_rip_record.EacLogRender`.
    # **5268 -> 5273** (2026-11-03, TASKS R114, a first pass a securing read replaced keeps its own -Z verdict): the merge snapshots the album pass's -Z facts before it replaces them; the snapshot is `first_pass_reread.snapshot`.
    # **5268 -> 5272** (2026-11-03, TASKS R118): `report_writer` is imported at module load, with why, so the close path imports nothing after a logout has taken the AppImage's mount.
    # **5268 -> 5272** (2026-11-03, TASKS R113): the finish handler hands the disc panel the disc's track count.
    # **5272 -> 5275** (2026-11-03, TASKS R112, review A1/A2/B1 of that day's Full run: one verdict for a track AccurateRip contradicts, on every surface): a rip's start blanks the disc panel's AccurateRip row.
    # **5275 -> 5278** (2026-11-03, TASKS R113, a cancelled rip's track kept "⟳ Ripping"): the finish handler ends the track table's live status.
    # **5268 -> 5271** (2026-11-03, review B4): hands the worker's securing-pass paranoia counts to `build_outcome`.
    # **5290 -> 5305** (2026-11-04, TASKS R128 (b)): `_flush_rip_report` takes the close's `ShutdownDeadline` and waits only what is left of it, with the docstring paragraph saying why (Critical rule 9: bound the whole shutdown). The flush lives here, so its bound does.
    # **5305 -> 5352** (2026-11-05, TASKS R133, the automatic CTDB repair): the repair's context frozen at finish, its hold set on the CTDB daemon, and the two settlement checks; the repair itself is its own mixin.
    # **5352 -> 5358** (2026-11-05, the fork's `.30`, round 38 lap 8 S16 and S17, our lap 9 S10): `disc.drive_declared`, read off the worker's reading beside `error_positions`.
    # **5358 -> 5371** (2026-11-11, round 39's G3, the record): the EAC-layout log's render keeps the worker's `retried_tracks` for the chase attempt number, and the two comments on when the log is re-rendered now say the repair does it too.
    # **5371 -> 5377** (2026-11-11, round 39, `.31`): `_merge_shipped_track` carries `.31`'s overruled agreement with the shipped read, as it carries the limit and the kept read; the merge rule lives here.
    # **5377 -> 5380** (2026-11-12, TASKS R53, the cache check once per drive): the rip start shows the cache note (`CacheCheckMixin`) where the rip begins.
    # **5377 -> 5388** (2026-11-13, each drive rips at its own read offset, the owner's rule of 2026-11-12): Start refuses a rip whose device is not the selected drive (one drive's offset paired with the other's audio), and the report's configured offset is the rip's drive's.
    # Both changes merged 2026-11-13: measured 5391 lines after the merge.
    # **5391 -> 5418** (2026-11-16, TASKS R155 and R156, the fork's round 40 lap 3 S13 and S14): `_merge_shipped_track` takes the kept read's `Kept read began:` from the shipped read's own log and records which pass's read the file holds (`kept_read_pass`), with why; the merge rule lives here, and the repair's wording that reads it is its own module (`track_record_repair.py`).
    # **5418 -> 5415** (2026-11-16, TASKS R88): the three spellings of the EAC-compatible log name became `sibling_names.eac_log_name`.
    # **5415 -> 5428** (2026-11-17, UX review V1): the finish handler hands the banner's level to the status line, and a rip cancelled after its read reads "cancelled" from its first line, never "Finished".
    # **5428 -> 5439** (2026-11-17, UX review E1): `_on_rip_error` and the finish handler's failure branch show the failure on the banner (`finish_wording.failure_banner_text`: the error's own words first, the hint after) and mark the status line with ✖.
    # **5439 -> 5454** (2026-11-17, UX review of 0.7.127, TASKS R182): a cancel reveals Force stop (M4), the stall notice's next step follows the cancel, and a cancelled rip's status names its folder and offers it (E2); the wording is `finish_wording.py`'s.
    # **5454 -> 5464** (2026-11-17, the fork's round 41 lap 5 S18): `_merge_shipped_track` carries the shipped read's `Other read:` lines with its read count, so a record that counts agreeing reads from them counts the reads the file came from; the merge rule lives here.
    # **5464 -> 5474** (2026-11-23, UX review of 0.7.127 M2, TASKS R179): the rip's track numbers go to `begin_rip` and the worker's `current_track` to `set_current_track`, for the one bar's "Track 5 of 14".
    # **5474 -> 5486** (2026-11-23, R181 follow-up): the finish handler keeps the status line's inputs (`FinishedLine`).
    # **5486 -> 5488** (2026-11-26, TASKS R249 follow-up, the owner's word: offer to rebuild an approved cyanrip compiled without the release option): the rip-finish path asks for the offer.
    # **5488 -> 5501** (2026-12-03, TASKS R160): the finish handler snapshots the worker's whole records for every report write and the failure report, as it does the ripper's own log verdict.
    # **5501 -> 5507** (2026-12-03, TASKS R163): the EAC-layout cache row gets the probe and time from the profile.
    # **5488 -> 5471** (2026-12-03, TASKS R206): lowered: `open_unknown_album_dialog` moved to `ui/main_window_picker.py`, beside the no-match offer, now that it carries the disc's CD-TEXT.
    # **-> 5490** (2026-12-03): R160's +13 and R163's +6 against R206's -17, merged.
    # **5488 -> 5489** (2026-12-03, TASKS R131): the error-positions block is handed the worker's `retried_tracks`.
    # **5489 -> 5497** (2026-12-03, TASKS R44): the EAC-layout log is handed the report's `disc.error_positions` block, read with an isinstance guard.
    # **5488 -> 5540** (2026-12-03, TASKS R201-R203): the post-rip step after the format copy (step 4 of the daemon), its plan frozen at the finish, `_rip_emphasis_handling` and `_on_derived_extras_done`; the step itself is `derived_extras.py`.
    # **-> 5551** (2026-12-03): the round 44 branches' changes to this module, merged.
    # **-> 5499** (2026-12-03): the round 44 branches' changes to this module, merged.
    # **5499 -> 5504** (2026-12-03, our round 44 lap 4 S10): Replace in the overwrite guard returns the params with `overwrite_existing`, and the new-folder and unknown-album rewrites clear it.
    # **-> 5556** (2026-12-03): `r44-sends` merged with the integration branch (R223 and R201-R203 both grew it).
    # **5556 -> 5561** (2026-12-03, R206, round 44): the mark read at Start onto the rip's record and written into `_last_disc`; the predicate lives in `main_window_disc_facts.py`: an unknown rip's tags from the disc's CD-TEXT, said in the report.
    # **5561 -> 5565** (2026-12-04, TASKS R263): wires the worker's `time_left` to the bar and takes the line away when the rip ends.
    # **5565 -> 5607** (2026-12-04, TASKS R263): the CTDB check, the FLAC check, the format copy and the disc image register their time-left lines when they start (counting the per-file callable each already takes) and drop them when they land.
    # **-> 5604** (2026-12-04, r45-eta merged with the session branch at b4934f92): R263's changes and R261/R262/R264's together.
    # **5604 -> 5611** (2026-12-05, TASKS R207): `release_found_by` read at Start onto the record and written into `disc` (v50).
    # R270 (2026-12-05) 5604 -> 5622: every bundle in the one folder of files to send, named for what it is
    # Merged 2026-12-05: R270 and R207 both grew it; the real count after the merge.
    # R245 (2026-12-05): freeing a drive after a scan declines while Set up drive's check reads it; R210: the embedded cover's limit handed to the post-rip daemon.
    # Merged 2026-12-07 (r45-quickwins with main): both branches grew it; the real count after the merge.
    # **5629 -> 5632** (merged 2026-12-07: TASKS R216's extras plan made before the cover, with R207 and R270)
    # **5632 -> 5640** (2026-12-07, TASKS R217: the two settings passed to the post-rip encode and the CTDB repair's context)
    # Merged 2026-12-07 on r45-batch (r45-resetup, r45-quickwins and r45-outputs on round 44's close): the real count after the merge, 5633 -> 5667.
    # **5667 -> 5669** (2026-12-14, TASKS R294): the report-bundle line says where the file goes, from the one sentence in help_content.
    # **6016 -> 6022** (2026-12-27, TASKS R456): the results line says a read was not slower where the lock closed.
    # **6022 -> 6038** (2026-12-28, TASKS R468): the rip is handed its repair check at Start, or the log says why not; the rule is in `ctdb/repair_first.py`.
    # 6064 -> 6065 (2026-12-28, TASKS R508: where the app's logs and their copies are, asked of `log_copies` or said in its one place.)
    # 6065 -> 6069 (Force stop says what it can cost, TASKS R511)
    # 6069 -> 6090 (TASKS R513, R515: what `.42` keeps of a killed rip)
    # 6090 -> 6095 (2026-12-28, TASKS R517 to R520: a move that keeps one whole copy is asked to stop, setup says up to twenty minutes from one place, and a button's height)
    # 6090 -> 6094 (TASKS R448, a track rebuilt from its reads)
    # 6116 -> 6119 (2026-12-28, TASKS R522: a close ends the programs that check and copy an album)
    # 6036 -> 6042 (R524: the pattern a rip was started with and the one Settings had,
    # kept with its record)
    # 6042 -> 6047 (TASKS R528: a track the ripper may have moved after a bad spot)
    # 6047 -> 6051 (2026-12-29 (TASKS R528, a doubted track's place is settled only where CTDB has it in line with the disc's other tracks): each surface asks `track_place`.)
    # 6051 -> 6053 (R532: what else goes on during the second look)
    "ui/main_window_rip.py": 6053,  # 2026-12-28 (TASKS R338): -92, the colon net is down: hardware showed cyanrip writes a real colon.  # 2026-12-28 (TASKS R88, cyanrip's own cut of a long name): +9, the installed ripper's version line in one method, read by the name check too.  # 2026-12-28 (TASKS R499, R500): +8, a look after the filled-in offset too, and which rip each after-rip step works for.  # 2026-12-28 (TASKS R487, R493): +4, the look after the first and after the last of Start's questions; the rule is in `main_window_one_start.py`.  # 2026-12-28 (TASKS R476, R477, R480): +14, a promised repair asked for or given up at Start, at the finish and when its check ends; the rule is in `main_window_promised_repair.py`.  # 2026-12-27 (TASKS R455): +41, the steps after a rip in one list, and each saying when its answer has landed.  # 2026-12-27 (TASKS R427): +10, what later work on a rip needs is kept for every finished rip, its cover's settings included, not only with the CTDB check on.  # 2026-12-27 (TASKS R454): +3, why the Cancel status no longer promises a force-stop in 5 seconds.  # 2026-12-27 (TASKS R428, the drive is asked about its tray on a thread): +7, the three threads that free a drive wait for our own question first.  # 2026-12-26 (TASKS R442): +11, cyanrip's record of the rip is filed once the bundle has its copy.  # 2026-12-26 (TASKS R436): +6, a rip whose log is not found names the folder that left.  # 2026-12-24 (TASKS R431, the *Disc template* that no rip read is gone): -3.  # 2026-12-24 (TASKS R430, an unlisted disc is named after the titles you type): +25, `_as_unknown_params` finds a free folder by the shared prediction, unlisted discs pass the check before Start, and the pattern the rip was named by reaches the tagging.  # 2026-12-24 (TASKS R425): +16, the post-rip step makes one `CoverRetry` a rip, hands it to both cover fetches and records what the second got no answer to.  # 2026-12-23: +5, `_last_disc` carries `ripper_system`, built by `record_system.report_block` from the worker's reading beside `drive_declared` (round 47 lap 1 S8).  # 2026-12-23 (TASKS R409, the rescue's answer kept for the session to read): +15.  # 2026-12-21 (TASKS R403, KDD-53): +46, the call sites of `rip_failure_evidence`: the watchdog records each stall once and logs when the rip speaks again; a rip cancelled before its log writes its minimal report too, on the report writer rather than in the finish slot; the report's path is reset at Start and joins the rip's bundle; and close logs a bundle it drops. The wording and the records are in `rip_failure_evidence.py`.  # 2026-12-21 (TASKS R399): +4, Start's refusal for an unlisted drive names Set up drive's disc search and its button (imported from the dialog), beside typing the offset in.  # 2026-12-19 (TASKS R334, D13 A): +13, a cancelled rip whose log was found runs the checksum step, and the comment saying why only that step; the block itself is `kept_tracks.py`.  # 2026-12-16 (TASKS R49, Stop this track on cyanrip .39's --stop-track-file): +2, each rip's worker handed to `_wire_stop_track`.  # 2026-12-16 (TASKS R377): +50, the cancelled rip's record noted at the cancel, the finish and the rescue's firing (`_note_cancelled_rips_record`) and handed to the rescue with its stop event, a new rip's Start setting that event (`_stop_post_cancel_rescue`), and the rescue's log line and comments saying it signals only that reader.  # 2026-12-16 (merge of R352 into 0.7.138): the real count after the merge, R352's lyrics step on the post-rip daemon beside R43's and R369's wiring.  # 2026-12-16 (merge of R43 into 0.7.138): the real count after the merge, R43's album-pass time limit from the scanned TOC beside R369's disc TOC.  # 2026-12-16: +3, the whole disc's TOC handed to the EAC-layout log (R369).  # 2026-12-16 (merge of R318, R213 and R212 into 0.7.138): both, the real count after the merge. 2026-12-16, TASKS R213: 5694 -> 5703, the release's work tags handed to the rip like the ISRC, and the colon net covering them. 2026-12-16, TASKS R318: 5690 -> 5694, the AAC bitrate handed to the post-rip encode and the CTDB repair's context. TASKS R49 (2026-12-16): +17, the finish hands the record's positions and the retried tracks to the rip pane and names the unreadable tracks in the status line. TASKS R44 (2026-12-16): +2, the securing pass's record handed to the error positions block. 2026-12-14 (merge of 0.7.137's cover and tags work): both, the real count after the merge. 2026-12-14: 5669 -> 5670, R350: choosing a cover file refreshes the panel's thumbnail. 2026-12-14 (merge of 0.7.137's harness and menus work): both, the real count after the merge. 2026-12-14 (R348): +1, the import of `run_window_modal`, which every question here now runs through (it holds only the window that asked). TASKS R357 (2026-12-14): +12, the rescue runs `cancel_rescue.rescue_after_cancel` (it waits past a read in flight before any signal), its log line and comment say so and no longer put the footer in `atexit`, and the module import. R254 (2026-12-14): +7, the finish handler starts the SATA link check, the report write forwards its answer and CTDB's log rewrite keeps it; the logic is `main_window_kernel_link.py`. Merged 2026-12-07 with TASKS R310 (the drive review): the real count after the merge  # 2026-12-28 (TASKS R457): +2, the drive's answer handed to the rip.  # 2026-12-28 (TASKS R512): +7, the report written as the last check lands, not 750 ms later.  # 2026-12-28 (TASKS R512): +8, a rip's pictures asked for as it begins, handed to its after-rip step, or let go; the asking is `cover_ahead.py`.
    # **4932 -> 4958** (2026-10-14, TASKS P1 #1, the disc ripped against the disc looked up): the scanned disc ID snapshotted at Start, carried into `_last_disc`, and the comparison shown on the banner, the status line and the log when the rip ends.
    # **392 -> 414 on 2026-09-15**: four declarations — the settings snapshot, the
    # gate inputs, and the two post-rip ledgers — with the measurement that made
    # them necessary. This file is the single source of truth for the shared
    # surface, so an undeclared attribute reachable only through `getattr` is the
    # hole it exists to close.
    # **414 -> 407 on 2026-09-15**: nine post-rip RESULT declarations struck. They
    # moved to `ui/post_rip_record.py`, where they are the album's rather than the
    # window's. The only ratchet entry this session that went DOWN.
    # **407 -> 427 (2026-09-21).** Seam declarations only — the cross-mixin
    # methods the consolidated window calls on `self`, plus the two blocker
    # predicates. This file growing is the type seam doing its job: an undeclared
    # cross-mixin call is a mypy error, which is how the wiring gets checked.
    # **427 -> 428** (2026-09-24, #36): the listener list's declaration.
    # **428 -> 441** (2026-09-24, #37 one home per setting): the seam declares SettingsMixin's methods and the open Setup & Updates window it refreshes.
    # **441 -> 446 (2026-09-24)**: `_script_console` declared beside
    # `_setup_center`, because SettingsMixin now re-renders the console too.
    # 446 -> 452 on 2026-09-28: the disc-read retry state (`_disc_retries`, `_disc_retry_timer`) DriveMixin reads, and `_start_disc_info`'s `automatic_retry` keyword.
    # 452 -> 453 on 2026-09-28: `_show_dependency_check_in_setup_center`, which ProvisioningMixin calls when the window opens.
    # **453 -> 456** (2026-10-05): the two drive-rate methods declared for the mixins that call them (2026-10-05).
    # **456 -> 457** (2026-10-05, TASKS.md, *Found while integrating*, item 1): `_last_reread_agreements` declared.
    # **457 -> 458** (2026-10-19, TASKS D2, `disallow_any_generics` retired): the imports for the same declarations on the seam.
    # **458 -> 469** (2026-10-26, run A on 0.7.112, the drive flicker): `_parked_disc` and the three cross-mixin methods `DiscReturnMixin` and `DriveMixin` call on each other, declared so mypy resolves them.
    # **458 -> 463** (2026-10-26, run B): the seam declares `_album_folder_settled` and `_post_rip_still_running`, which the acceptance session now asks before it packs.
    # **-> 474** (2026-10-26): the entries above landed together on one branch.
    # **474 -> 482** (2026-10-29, TASKS R96): the three release-picker fields and the two MainWindow methods `ReleasePickerMixin` uses, declared so mypy resolves them.
    # **482 -> 483** (2026-11-03, TASKS R96, the unknown-album offer): `open_unknown_album_dialog` declared, which `ReleasePickerMixin`'s held offer calls, so mypy resolves it; the hold itself lives in `main_window_picker.py`, keeping `main_window.py` at its cap.
    # **482 -> 484** (2026-11-03, TASKS R62, who cancelled a rip): the seam declares `_rip_cancel_cause`.
    # **485 -> 488** (2026-11-03, TASKS R107): the seam declares `_save_config_or_report`.
    # **488 -> 490** (2026-11-03, TASKS R96): the seam declares `run_dependency_check_async`'s `launch` marker, which the formatter wraps onto three lines.
    # **490 -> 541** (2026-11-05, TASKS R133, the automatic CTDB repair): the repair's slots and the cross-mixin stubs it and RipMixin call.
    # **541 -> 546** (2026-11-11, round 39's G3, the record): the type-only stub for `_rewrite_eac_log_with_ctdb`, which the repair mixin now calls.
    # **546 -> 559** (2026-11-12, TASKS R53, the cache check once per drive): the `CacheCheckMixin` methods its siblings call, its dialog attribute, and `_drive_being_freed`, which it calls on DriveMixin.
    # **546 -> 550** (2026-11-13, each drive rips at its own read offset, the owner's rule of 2026-11-12): the seam stubs for `_selected_drive_offset` and the writer's new `source` parameter.
    # Both changes merged 2026-11-13: measured 563 lines after the merge.
    # **563 -> 575** (2026-11-17, UX review of 0.7.127 F1/F2/F4: answering No to the first-run setup question means no): the seam declares the first-run answer and notice methods, `_host_stack_ready`, the setup-run count and the held cyanrip offer, which the mixins now use across each other.
    # **575 -> 576** (2026-11-17, follow-up to UX review F1: No holds on later launches): the seam declares `_first_run_question_pending` and `_setup_tools_found`.
    # **576 -> 578** (2026-11-17, UX review of 0.7.127, TASKS R182): two cross-mixin stubs for the empty-state line, `_sync_no_drive_notice` and `_setup_notice_shown`.
    # **578 -> 581** (2026-11-23, R181 follow-up): `_finished_line` declared, which the CTDB-repair mixin reads.
    # **581 -> 583** (2026-11-25, the owner's reinstall log): the seam declares `_disc_waits_for_ripper` and `_on_drive_changed`.
    # **583 -> 585** (2026-11-25, TASKS R248, the owner after reinstalling: say when there is nothing to redo): the seam declares `_selected_drive_setup_facts`.
    # **585 -> 587** (2026-11-25, TASKS R245, the owner's log: a disc read must not start beside Set up drive's check): the seam declares the two cache-check methods.
    # **587 -> 588** (2026-11-26, TASKS R249 follow-up, the owner's word: offer to rebuild an approved cyanrip compiled without the release option): the seam declares `_offer_ripper_rebuild`.
    # **588 -> 589** (2026-12-03, TASKS R201-R203): declares `derived_extras_done`.
    # **-> 593** (2026-12-03): the round 44 branches' changes to this module, merged.
    # **593 -> 594** (2026-12-03, R206, round 44): the declaration of `_tags_came_from_cd_text`, so the rip mixin can call it: an unknown rip's tags from the disc's CD-TEXT, said in the report.
    # **594 -> 601** (2026-12-04, TASKS R263): declares the `WorkTimeMixin` methods the other mixins call.
    # **-> 605** (2026-12-04, r45-eta merged with the session branch at b4934f92): R263's changes and R261/R262/R264's together.
    # **605 -> 611** (2026-12-05, TASKS R207): `_on_mb_release_detail` and `_release_found_by_now` declared, which `FindReleaseMixin` and `RipMixin` call.
    # **605 -> 608** (2026-12-05): the rip-on-insert arm declared for DriveMixin (TASKS R214).
    # Merged 2026-12-07 (r45-quickwins with main): both branches grew it; the real count after the merge.
    # (r45-quickwins) +4 2026-12-03: the recorder's three new keywords (R152, R163, R250); +4 2026-12-03: the recorder's three new keywords (R152, R163, R250); +4 2026-12-04: `run_console_script` declared for the console's Run (R262)
    # Merged 2026-12-07 on r45-batch (r45-resetup, r45-quickwins and r45-outputs on round 44's close): the real count after the merge, 624 -> 627.
    # 2026-12-24 (TASKS R322, what a drive does when asked for C2): +2.
    # 725 -> 729 (a test cut short gets its file to send, TASKS R510)
    # 729 -> 730 (Force stop says what it can cost, TASKS R511)
    # 730 -> 731 (2026-12-28, TASKS R517 to R520: a move that keeps one whole copy is asked to stop, setup says up to twenty minutes from one place, and a button's height)
    # 743 -> 744 (2026-12-29 (TASKS R528, a doubted track's place is settled only where CTDB has it in line with the disc's other tracks): each surface asks `track_place`.)
    # 744 -> 752 (2026-12-29 (TASKS R532, issue #738: a disc scan ends when the drive stops answering, not at 300 s))
    # 752 -> 758 (2026-12-29, R532's review: the second look is not a scan, main_window_disc_text.py)
    # 758 -> 771 (R532: what else goes on during the second look)
    "ui/main_window_shared.py": 771,  # 2026-12-28 (TASKS R457): +6, the seam for them.  # 2026-12-28 (TASKS R499, R500, R502): +14, the selected drive, the rip a step works for and what a close says, declared for the mixins.  # 2026-12-28 (TASKS R487, R488, R489, R495): +13, Start's door and what a close would stop, declared for the mixins.  # 2026-12-28 (TASKS R477): +10, the promised repair, declared for the mixins that ask about it.  # 2026-12-28 (TASKS R465): +4, the exit check's drive, declared for the restart after an update.  # 2026-12-27 (TASKS R455): +3, the same signal and count, declared for the mixins.  # 2026-12-27 (TASKS R427): +4, the two methods RipMixin calls on the re-make and the cover's mixins.  # 2026-12-27 (TASKS R428, the drive is asked about its tray on a thread): +7, the reader's attributes, its signal and two methods the poll calls.  # 2026-12-25 (TASKS R434): lowered: an import gone.  # 2026-12-24 (TASKS R418, a drive that goes away): +12, the watch's attributes, its signal and the cross-mixin methods, declared for mypy.  # 2026-12-24 (TASKS R425): +1, the event's declaration.  # 2026-12-23 (TASKS R409, the two names the mixins share): +5.  # 2026-12-16 (TASKS R49, Stop this track on cyanrip .39's --stop-track-file): +4, the mixin's two methods declared for the other mixins.  # 2026-12-16 (merge of R352 into 0.7.138): the real count after the merge, R352's declaration beside R43's and R369's.  # 2026-12-16 (merge of R43 into 0.7.138): the real count after the merge, R43's declarations beside R369's.  # 2026-12-16: +3, the declaration of DiscFactsMixin._disc_toc_now (R369).  # 2026-12-16: 635 -> 641, R209: the CTDB mixins' methods and `_archive_has_none_for` that the cover mixin calls, declared on the seam. 2026-12-14 (merge of 0.7.137's cover and tags work): both, the real count after the merge. 2026-12-14: 631 -> 632, R351: _rip_metadata_for declared on the seam for the tag view. 2026-12-14: 627 -> 631, R350: the cover refresh and the file chooser declared on the seam. 2026-12-14 (merge of 0.7.137's harness and menus work): both, the real count after the merge. 2026-12-14 (R348): 621 -> 625, `_single_windows` declared for the mixins. 2026-12-14 (R348): 627 -> 621, down: the Setup & Updates attribute and hook left. R254 (2026-12-14): +5, the KernelLinkMixin methods RipMixin calls and its signal, declared so mypy resolves them. +4 2026-12-03: the recorder's three new keywords (R152, R163, R250); +4 2026-12-03: the recorder's three new keywords (R152, R163, R250); +4 2026-12-04: `run_console_script` declared for the console's Run (R262); merged 2026-12-07 with TASKS R310's drive review methods: the real count after the merge  # 2026-12-28 (TASKS R512): +6, the asking ahead, declared for the mixin that begins and ends it.
    # **953 -> 989 on 2026-09-08**: `_on_pick_ripper_build`, a thin caller that
    # opens the picker and hands the commit to `_begin_ripper_install` — the
    # install path already here. It belongs in this file precisely BECAUSE it is
    # thin: putting a one-`exec`-and-delegate method in its own module would
    # separate it from the install it delegates to, which is the split that makes
    # a second install route look reasonable later.
    # **989 -> 1019 (2026-09-21).** `_modal_floor_blocker` split out of
    # `_interruption_blocker`, which now delegates to it. Two questions were
    # sharing one answer — *"may I interrupt this person?"* and *"may I stack on
    # what is already on screen?"* — and the wide one would have dropped the
    # resolution of a missing required dependency because the window was not yet
    # visible.
    # 1019 -> 1020 on 2026-09-28 (+1, the import: every stock message box goes through `ui/message_boxes.py`, so its text is shown as written (PlainText) and never read as markup).
    # **1020 -> 1023 (2026-09-28)**: `import html`, and the ripper update's build
    # pin is html-escaped into the setup dialog's RichText intro, with the comment
    # saying so (tests/test_labels_state_their_text_format.py checks this builder).
    # **1023 -> 1004** (2026-10-05, the setup wizard's intro shows its list as a list): down: the ripper update's `SetupCopy` moved to `host_setup_dialog.ripper_update_copy`, and `import html` with it.
    # **1004 -> 1006** (2026-10-26, peer review 2.6): its value tooltips / progress dialog go through `ui/plain_text.py` so outside text is never read as markup; the wrapping sits at each call it guards.
    # **1006 -> 1087** (2026-11-03, TASKS R96): the automatic cyanrip offer waits for the main window instead of being dropped (`_hold_automatic_ripper_offer`), and `_interruption_blocker` is split into the reasons that drop a held offer (`_no_one_to_ask`) and those that delay it (`_rip_blocker`, `_modal_floor_blocker`), with the docstrings that say why the user-started check is not held. Beside the check whose answer it holds.
    # **1087 -> 1093** (2026-11-03, review of that day's Full run, B2): the cyanrip install offer is deleted when it closes, with why, beside the line that sets it; its sibling box already did.
    # **1093 -> 1112** (2026-11-17, UX review of 0.7.127 F1/F2/F4: answering No to the first-run setup question means no): the automatic cyanrip offer is not shown while no ripper is installed, and the install offer asks a plain question with the record under Show Details.
    # **1112 -> 1185** (2026-11-26, TASKS R249 follow-up, the owner's word: offer to rebuild an approved cyanrip compiled without the release option): `_offer_ripper_rebuild`, `_on_rebuild_ripper_clicked` and the status-bar note, beside the ripper installs they start.
    # **1185 -> 1207** (2026-12-04, TASKS R262): Change cyanrip build… asks the cyanrip check for the published builds and the check's answer reaches the open window; one title for the check's answers.
    # **1207 -> 1266** (2026-12-04, TASKS R262): Check for updates starts both checks and shows one reply with an install for each (`_maybe_answer_updates`, `_show_updates_reply`, `_on_updates_reply_answered`; the words are `update_reply.py`'s), and the download window's bar shows its percentage and time left. Beside the two checks it waits for, because a reply in another module would reach into both.
    "ui/main_window_update.py": 1300,  # 2026-12-28 (TASKS R165): +13, the app check has its own method, asked by Run tests too.  # 2026-12-28 (TASKS R336): +9, the launch check for the wrong cyanrip waits for a running rip instead of being skipped until the next launch.  # 2026-12-28 (TASKS R489, R495): +5, the restart question says what it stops, and asks again when that has changed.  # 2026-12-28 (TASKS R484): +2, when the new copy was started, for the exit check.  # 2026-12-28 (TASKS R465): +7, the restart finishes freeing the drive before it leaves.  # 2026-12-25 (TASKS R432): lowered: two local Qt imports gone with the question they asked.  # 2026-12-14 (R348): +1, the import of `run_window_modal`, which every question here now runs through (it holds only the window that asked).
    # One record type and the per-album store it lives in, cohesive. **-> 304** (2026-11-03, TASKS R51 and R62 meeting): `EacLogRender` keeps what the EAC-layout log was rendered from, who cancelled included, so CTDB's later answer renders it the same way.
    # **304 -> 307** (2026-11-05, TASKS R133, the automatic CTDB repair): the repair's step label.
    # **307 -> 315** (2026-11-11, round 39's G3, the record): `EacLogRender.retried_tracks`, so a render after CTDB or the repair numbers the chase attempt as the first did.
    # **315 -> 318** (2026-12-03, TASKS R160): the record carries the rip's whole cyanrip records to every report write.
    # **315 -> 319** (2026-12-03, TASKS R44): `EacLogRender.error_positions`, so a render when CTDB answers keeps the positions.
    # **315 -> 317** (2026-12-03, TASKS R201-R203): `PostRipRecord.derived_extras`.
    # **-> 324** (2026-12-03): the round 44 branches' changes to this module, merged.
    # **324 -> 327** (2026-12-03, R206, round 44): `PostRipRecord.tags_from_cd_text`, frozen at Start: an unknown rip's tags from the disc's CD-TEXT, said in the report.
    # **327 -> 330** (2026-12-05, TASKS R207): `PostRipRecord.release_found_by`, frozen at Start.
    # 344 -> 348 (R524: the pattern a rip was started with, and whether its disc is listed)
    # 348 -> 334 (2026-12-29: code nothing used, removed)
    "ui/post_rip_record.py": 334,  # 2026-12-28 (TASKS R477): +2, whether the person was told that a repair will not be made.  # 2026-12-16: +5, the log's disc TOC kept for its re-render when CTDB answers (R369).  # R254 (2026-12-14): +7, the album's `kernel_link` check, and the EAC-layout render that passes it on.
    # **1658 -> 1659** (2026-09-24, the sweep that retired the old ripper's name): comments now name the old ripper by its role rather than its name, which reflowed a few lines.
    # **1659 -> 1667** (2026-09-28, the 2026-09-28 Full run's five 2-of-14 rips that said "not in CTDB"): the Details-tab line for a partial rip shows the verdict's own "not run" sentence and can never fall through to "this disc isn't in the database".
    # **1667 -> 1681** (2026-10-05, every label given its text by `setText` states its format, tests/test_labels_given_text_later_state_their_format.py): the eight labels given a value later (status, stall notice, verdict banner, read effort, comparison, CTDB, reconciliation, loudness) state PlainText; the status line's comment says it shows cyanrip's own fatal sentence.
    # **1681 -> 1676** (2026-10-14, TASKS P1 #1, the disc ripped against the disc looked up): lowered: the downgrade assembly moved to `verdict.apply_downgrades`.
    # **1676 -> 1696** (2026-10-19, P1): the CTDB line says "matched N of M submissions; K disagree" for an outvoted match, and the colour takes the rip log so a match beside a track AccurateRip rejected is amber.
    # **1696 -> 1703** (2026-10-21, TASKS R43): per-track CTDB results. The new logic lives in its own modules (`ctdb/sweep.py`, `ctdb/matching.py`, `ctdb/track_wording.py`); this file only carries the result to its readers.
    # **1703 -> 1718** (2026-10-21, TASKS R43): the whole-disc offset sweep: a match names its offset and a no-match the range tried; the sweep itself is in `ctdb/sweep.py` and the matching in `ctdb/matching.py`.
    # **1718 -> 1721** (2026-10-26, TASKS R43, the CTDB localisation): the results pane passes the localisation to the shared per-track sentence, which does the wording.
    # **1718 -> 1747** (2026-10-26, the owner's EAC-parity plan of record, row 8): `_status_cell`, the Status column's ⚠ for a track AccurateRip contradicts, where it showed the ripper's "ripped successfully". The rule is `verdict.track_accuraterip_contradiction` and the tooltip's words are `track_proof.contradiction_sentence`; this is the cell that shows them.
    # **-> 1750** (2026-10-26): the entries above landed together on one branch.
    # **1750 -> 1759** (2026-10-26, peer review 2.6): its value tooltips / progress dialog go through `ui/plain_text.py` so outside text is never read as markup; the wrapping sits at each call it guards.
    # **1759 -> 1834** (2026-11-03, the owner's word for 0.7.119, "do 1 - 4 as recommended", item 1): a CTDB-only disagreement is a NOTE, never WRONG. The note line under the status line (built, named, cleared), `_render_ctdb_note` (rewrites each row's Status cell when the rip log or the CTDB answer arrives, whichever is last) and `_status_cell`'s ⓘ branch. The decision and the wording are the new focused module `ctdb_disagreement.py`; this is the pane that shows them.
    # **1834 -> 1863** (2026-11-05, TASKS R133, the automatic CTDB repair): the repair's own result line, under the CTDB verdict.
    # **1863 -> 1875** (2026-11-17, UX review L1): `changeEvent` re-chooses every status colour when the desktop's palette or theme changes under the open window; the mechanism is `status_colours.apply_status_style` / `reapply_status_styles`.
    # **1875 -> 1929** (2026-11-17, UX review V1): the banner ends with one plain next step for the tracks AccurateRip contradicts (`finish_wording.next_step_sentence`), carries the technical sentence in its tooltip, and reports its level to the window (`verdict_level`).
    # **1929 -> 2005** (2026-11-17, UX review E1): a failed rip is shown on the verdict banner at the error level (`show_failure`), its sentence first and any partial verdict after it, beside an **Open log** button that hands the app log to the desktop.
    # **2005 -> 2007** (2026-11-17, UX review of 0.7.127), W2: the unvalidated-CTDB line says "not yet validated on real drives" instead of naming KDD-16, with the comment saying why.
    # **2007 -> 2015** (2026-11-17, merging the UX-review branches): the next step is not added over a downgraded verdict (another album's disc, an unapproved ripper), where re-ripping is the wrong advice and the banner must word the verdict as the report does.
    # **2015 -> 2060** (2026-11-17, UX review of 0.7.127, TASKS R182), E2: the cancelled rip's **Open folder** button beside the banner, `offer_cancelled_folder`, and its clearing at the next rip.
    # **2060 -> 1870** (2026-11-23, UX review of 0.7.127 M2/M3/V2, TASKS R179/R181): lowered. The results table, its Tracks tab and the second progress bar are gone, and the cell renderers moved to `ui/track_results.py`; added are the reconciled verdict line, the label on the one bar, the Details tab's empty state, `track_results_changed` and the honest minimum height of the header (`_fit_minimum_height`).
    # **1870 -> 1913** (2026-12-04, TASKS R263): the time left inside the one bar (`set_time_left`, `time_left_text`), paced to about one change every ten seconds.
    # **1913 -> 1932** (2026-12-04, TASKS R263): the Details tab's line for the post-rip jobs' time left (`set_work_lines`, `work_text`).
    "ui/rip_progress.py": 1971,  # 2026-12-27 (TASKS R427): +6, the row that offers a missing cover again, built in `cover_again_row`.  # 2026-12-21 (TASKS R403): +4, `current_track()`, the track the bar names, read by the stall record.  # TASKS R49 (2026-12-16): +21, the pane keeps the record's positions and the retried tracks beside the log (cleared with it) and hands them to the cells. 2026-12-14 (R348): +8, the file viewer opens beside the window instead of blocking it (a window to read never holds another).
    # **230 -> 301** (2026-11-17, UX review of 0.7.127 A2, TASKS R183): the Rip menu's Start rip is bound here, beside the button it stands for, so the action's enabled state comes from the button's one computation and its trigger presses the button (focus first, so a track title being typed is committed). Still one job: the rip buttons and what they hand the window.
    # **301 -> 337** (2026-11-17, UX review of 0.7.127, TASKS R182), M4: Force stop is shown during a rip only once a cancel was asked for (`set_cancel_requested`), and for the whole of a disc scan, where it is the only way out; the reasoning is beside the one line that decides it.
    # **337 -> 352** (2026-12-05, TASKS R224): Start rip, Cancel and Force stop take the shared 44 px commit height, with why beside the loop that sets it.
    # **352 -> 363** (2026-12-05): `press_start`, rip on insert's door to the one Start handler (TASKS R214).
    # **337 -> 338** (2026-12-05, TASKS R216: the ticked formats carried to the rip's parameters)
    # Merged 2026-12-07 on r45-batch (r45-resetup, r45-quickwins and r45-outputs on round 44's close): the real count after the merge, 363 -> 364.
    # 443 -> 444 (Force stop says what it can cost, TASKS R511)
    # 444 -> 456 (TASKS R513, R515: what `.42` keeps of a killed rip)
    # 456 -> 458 (2026-12-28 (TASKS R513): the Force stop tooltip by build, as plain text.)
    "ui/rip_controls.py": 458,  # 2026-12-24 (TASKS R431, the *Disc template* that no rip read is gone): -3.  # 2026-12-24 (TASKS R430, an unlisted disc is named after the titles you type): -1, the setting that did nothing is gone.  # 2026-12-16 (TASKS R49, Stop this track on cyanrip .39's --stop-track-file): +83, the button beside Cancel (44 px, Alt+K), what it stops and why it is greyed out on its tooltip and accessible description, reset with the rip. One job still: the rip's start and stop controls.
    # **1303 -> 1304 on 2026-09-18**: one line: the new field preserved alongside its sibling, since Settings not modelling a field is exactly how it would get silently reset.
    # **1304 -> 1319 (2026-09-21).** Corrected the secure-re-read label and
    # tooltip, which called an AGREEMENT COUNT a ceiling, and the Picard checkbox,
    # which read as automatic when the only path to Picard is a dialog the user
    # opens. The growth is the comment recording where the wrong gloss came from
    # (our own dependency contract) so the next reader does not "correct" it back.
    # **1319 -> 1361 (2026-09-22).** Fourteen tooltips rewritten to the
    # maintainer's stated standard: a true/false setting names BOTH outcomes
    # ("on: X. off: Y."), a value setting names what the values mean and what
    # each produces. The old tooltips described the CONTROL ("verify the FLAC
    # files after ripping") rather than the CONSEQUENCE, so the answer to "what
    # happens if I leave this off?" was nowhere on screen. Growth is text, not
    # branching. Measured after `ruff format`, per this table's own correction.
    # **1361 -> 1372 (2026-09-22)** (+11): a tooltip for the Naming scheme
    # dropdown, which had none. It is the only control here that rewrites two
    # other fields, so it was the worst one to leave unexplained — and every
    # tooltip test in this repo started from the set of tooltips, which cannot
    # report an absence. The sweep now starts from the set of controls.
    # **1372 -> 1406 (2026-09-23)**: `apply_user_edits` — OK writes only what the
    # user changed, so a value saved while the dialog was open is not reverted.
    # Net of removing the two duplicate-door buttons.
    # **1406 -> 1382 (2026-09-24): it SHRANK.** `apply_user_edits` moved to
    # `user_settings.py`, the pure module the acceptance run and the rip report
    # now share, which paid for the theme-aware colour lines that had taken the
    # file to 1412.
    # **1382 -> 1381** (2026-09-24): shrank by one; recorded at its real length.
    # **1381 -> 1335** (2026-09-24, #37 one home per setting): down: seven controls moved to their homes, net of OK/Apply/Cancel/Restore Defaults.
    # **1335 -> 1336** (2026-09-24, the sweep that retired the old ripper's name): comments now name the old ripper by its role rather than its name, which reflowed a few lines.
    # **1336 -> 1337** (2026-09-25, D18: `%N`/`%M` work everywhere): the template tooltip lists `%N` and `%M`.
    # **1337 -> 1340** (2026-09-28, the round-28 Full run): a blocked save hands the form's values to `log_issues`, so the log names the refused value.
    # **1337 -> 1362** (2026-09-28, the `-Z` wording): the secure re-read row is "Extra matching reads to trust a track" (N+1 identical reads, not N), Max retries' tooltip says it is also the whole-track read ceiling and what 0 really does, and the comment that claimed the 2026-09-21 rename fixed every place says which one it missed.
    # **1362 -> 1378** (2026-09-28, Max retries vs the secure re-read): both spin boxes join the validated widgets and revalidate as they move, because two in-range spin boxes can now make an invalid pair; the banner lists a pair rule's message once.
    # **1381 -> 1382** (2026-09-28, round 29 lap 1 S37-S39: the fork's proposed repeat-limit wording, `Done; (repeat limit of %i reads reached; at most %i reads agreed)`): the secure re-read row's comment names both wordings.
    # **1382 -> 1388** (2026-10-05, every label given its text by `setText` states its format, tests/test_labels_given_text_later_state_their_format.py): the validation banner (it quotes what was typed) and the filename preview (it renders the user's template) state PlainText.
    # **1388 -> 1373** (2026-10-07, the inert Re-compress FLACs setting removed on the maintainer's ruling): lowered: the greyed-out Re-compress FLACs row, its save and its preset wiring.
    # **1373 -> 1390** (2026-10-16, TASKS R20 part 2, round 35): the `Disc ISRC` checkbox, its tooltip and save key.
    # **1390 -> 1412** (2026-10-20, the owner's word "yes, read twice by default"): the second-read checkbox and its tooltip, which says what turning it off gives up.
    # **1412 -> 1415** (2026-10-26, peer review 2.6): its value tooltips / progress dialog go through `ui/plain_text.py` so outside text is never read as markup; the wrapping sits at each call it guards.
    # **1415 -> 1427** (2026-11-03, the WAV warning): the WAV warning says what a WAV keeps and loses (title, artist, album, track number, year and genre kept; album artist, disc number, the MusicBrainz IDs and cover lost), from `WAV_KEPT_TAGS`, the measured list a test checks against our own transcode's output, built from that value, so it states PlainText.
    # **1427 -> 1450** (2026-11-05, TASKS R133, the automatic CTDB repair): the *Repair from CTDB after a rip* box.
    # **1450 -> 1453** (2026-11-12, the EAC-compatible log on by default): choosing the Archival goal ticks the log, through `goal_presets.turns_on_eac_log`, the predicate `apply_preset` reads, so the dialog and a script's `set rip_goal` cannot disagree. It sets the dialog's own widget in the goal handler beside the others it sets.
    # **1450 -> 1465** (2026-11-13, each drive rips at its own read offset, the owner's rule of 2026-11-12): the read-only offset line shows the selected drive's offset, passed in by the window.
    # Both changes merged 2026-11-13: measured 1468 lines after the merge.
    # **1468 -> 1485** (2026-11-17, UX review L1): `changeEvent` re-chooses the validation banner's colour when the desktop's palette or theme changes with the dialog open.
    # **1485 -> 1629** (2026-11-23, TASKS R180, UX review S1, S2 and L3): the rows regrouped under Output, Accuracy, After a rip and Advanced, each with a comment heading; the line under the Goal and its refresh; `_goal_set_controls`, read off `GoalPreset` through the home table; the read offset row's **Set up drive…** button and `set_drive_offset`, which greys it with a reason when no drive is selected; a refused save scrolling to its field; and the module docstring saying why this door is not the 2026-09-23 one. The layout itself went to `settings_groups.py` rather than here.
    # **1649 -> 1701** (2026-12-03, TASKS R201-R203): the three new rows (the image's cue style, the de-emphasised copy, the HDCD check), built inline because every Settings sweep reads this file's source (labels, tooltips, scroll guard, option wording).
    # **1731 -> 1748** (2026-12-05): the When a disc goes in row (TASKS R214).
    # **1748 -> 1757** (2026-12-05, TASKS R307): its committing button takes the shared 44 px height, with why.
    # **1703 -> 1725** (2026-12-05, TASKS R217: the four new formats in Output format, and the format warning says what each cannot keep)
    # **1725 -> 1774** (2026-12-05, TASKS R216: the Also make row, what its ticked formats cannot keep, and its reads, resets and change wiring)
    # **1774 -> 1789** (2026-12-05, TASKS R218: the Playlist box and its read)
    # **1789 -> 1822** (2026-12-07, TASKS R217: the Opus bitrate and Vorbis quality spin boxes, live while their format is made)
    # (r45-outputs) +20 2026-11-23: dropdowns shrink in a narrow window (DejaVu Sans measured 13 px of sideways scroll in CI), with why; R264 (2026-12-04) 1701 -> 1703: one label on a button that opens a file picker
    # Merged 2026-12-07 on r45-batch (r45-resetup, r45-quickwins and r45-outputs on round 44's close): the real count after the merge, 1757 -> 1876.
    # **1974 -> 1975** (2026-12-27, TASKS R456): the help says what a drive that ignores a speed gets.
    # **1975 -> 1978** (2026-12-28, TASKS R468): the repair's tooltip says what having it on saves.
    "ui/settings_dialog.py": 1978,  # 2026-12-24 (TASKS R431, the *Disc template* that no rip read is gone): -14.  # 2026-12-24 (TASKS R430, an unlisted disc is named after the titles you type): -11, the setting that did nothing is gone.  # 2026-12-16 (merge of R314-R316 and R292, R225, R137 into 0.7.138): the real count after the merge, R225's re-marking of refused fields on a theme change beside R352's, R43's and R318's rows.  # 2026-12-16 (merge of R352 into 0.7.138): the real count after the merge, R352's Lyrics row beside R43's CTDB row and R318's AAC bitrate.  # 2026-12-16 (merge of R43 into 0.7.138): the real count after the merge, R43's *Send verified rips to CTDB* row, off and greyed with its note, beside R318's AAC bitrate.  # 2026-12-16, TASKS R318: 1907 -> 1940, AAC in the format box, its bitrate row and the `.m4a` clash said under Also make. 2026-12-14 (R348): 1905 -> 1907, the update channel's two items name themselves Stable and Beta, each with what it means. 2026-12-14 (R348): 1897 -> 1905, the offset row names its home instead of a second door, and the update channel is a row on Advanced. +21 2026-12-14 (R282): the groups are tabs under the Goal, the form a FitScrollArea, and a refused save shows its field's tab. +20 2026-11-23: dropdowns shrink in a narrow window (DejaVu Sans measured 13 px of sideways scroll in CI), with why; R264 (2026-12-04) 1701 -> 1703: one label on a button that opens a file picker; R210 (2026-12-05) 1703 -> 1731: the Embedded cover art size row, a drop-down that keeps a hand-edited size as its own entry
    # **802 -> 832** (2026-09-25, TASKS `stateful:table-immutable-during-rip`): the belt, a locked table refuses a rewrite from code as well as an edit from the user, plus a corrected docstring.
    # **832 -> 852** (2026-09-30): `edit_track_title`, the script's `track-title`, through the model's own flags/setData so a locked table refuses it as it refuses a user.
    # **852 -> 867** (2026-10-05, TASKS C6): `designed_column_widths`, the one composition of the column widths, which the table applies and the conformance matrix reads as the design, so the two cannot disagree about which cut-off cells the design chose. Beside the parts it composes.
    # **867 -> 889** (2026-10-26, run A on 0.7.112, the drive flicker): `restore_edits`, putting back what `album_metadata`/`tracks`/`selected_track_numbers` returned, so the same disc returned to the drive keeps the user's typing. It writes the widget's own fields, so it lives beside the readers it inverts.
    # **889 -> 893** (2026-10-26, peer review 2.7): the album YEAR is refused when it is `.` or `..`, because `%y` (cyanrip's `{date}`) puts it in the path verbatim; `path_reference_issue` is the directory-reference half of `path_segment_issue`, called by the argv chokepoint and the track table.
    # **893 -> 914** (2026-10-26, TASKS R88, the owner's interim): `validate` refuses a name over 255 bytes with the specific message, beside the other point-of-entry path checks; the rendering is `cyanrip_name_lengths`.
    # **914 -> 928** (2026-11-03, TASKS R113, a cancelled rip's track kept "⟳ Ripping"): `STATUS_STOPPED` and `end_track_status`: a track still shown as ripping when the rip ends reads "⚠ Stopped".
    # **928 -> 944** (2026-11-03, the default pane split): `height_for_rows`, the height this widget needs for N whole rows, read from its own layout, which the window uses as the track list's floor on its first split.
    # **944 -> 946** (2026-11-17, UX review V1): the "Rip only these" action takes its label from `finish_wording.RIP_ONLY_THESE`, the label the banner's next step names.
    # **946 -> 1131** (2026-11-23, UX review of 0.7.127 M2/V3, TASKS R179/R181): the one track list gains the results columns: the model shows the rip's cells (`set_results`, `has_results`, `result_for`, a PlainText tooltip role) and the widget hides Verified until a rip fills it and the detail columns until asked (`set_detail_columns_visible`, the header's right-click switch). The cells are rendered in the new focused module `ui/track_results.py`; this widget only displays them.
    # 1176 -> 1182 (R524: two tracks with one name refused before Start)
    # 1182 -> 1233 (2026-12-29, R532's review: an accepted offer keeps what was typed)
    # 1233 -> 1262 (R532: what else goes on during the second look)
    "ui/track_table.py": 1262,  # 2026-12-24 (TASKS R430, an unlisted disc is named after the titles you type): +3, `validate` takes an unlisted disc, whose blanks are not faults.  # 2026-12-16 (TASKS R49, Stop this track on cyanrip .39's --stop-track-file): +20, `ⓘ Stopped on request`, kept when cyanrip's outcome line follows, and the status reader that keeps it.  # 2026-12-14: 1131 -> 1153, R351: the rows' menu gains Show the tags…, and building it is split from showing it.
    # 600 lines on arrival (2026-11-23, UX review of 0.7.127 M2/V3, TASKS R179/R181). **One job, kept as
    # one module**: every cell the one track list shows about a ripped track. About half is the
    # AccurateRip and EAC CRC renderers and their tooltips, moved unchanged from `ui/rip_progress.py`
    # whose results table they rendered; the rest is the Status and Verified cells built on them.
    # 653 -> 659 (TASKS R448, a track rebuilt from its reads)
    # 659 -> 689 (TASKS R528: a track the ripper may have moved after a bad spot)
    # 689 -> 690 (2026-12-29 (TASKS R528, a doubted track's place is settled only where CTDB has it in line with the disc's other tracks): each surface asks `track_place`.)
    "ui/track_results.py": 690,  # TASKS R49 (2026-12-16): +35, the Status cell says "⚠ Unreadable on this drive" with every read in its tooltip, and `result_cells` asks the one decision. 2026-12-09 (R141): +18, the EAC cell says the log's words over disagreeing reads
    # +184 on 2026-09-04: `_do_expect_rip_complete`, plus the freshness marker
    # in `_do_rip` and the sentinel beside `MAX_RIP_WAIT_S`. Mostly comment, and
    # the comment is the load-bearing part twice over: the verb replaces
    # `expect-status Done`, a claim about the DISC wearing a claim about the run,
    # and its first two versions each carried a defect a reader would otherwise
    # reintroduce (the completion footer counts against the disc, not the
    # selection; and the freshness marker has to be taken ahead of `rip`'s
    # refusal paths, not on its success path). The handler stays beside the one
    # it replaces because a reader comparing the two needs them in one file, and
    # the marker has to live in `_do_rip` because that is the step it is about.
    # +43 on top of the earlier raise: `abort-if-failed` scoped to its own
    # section, plus the section marker in `_do_log`. The comment carries the
    # refutation as well as the fix — an adversarial reviewer showed the
    # scenario first given for this was wrong, so the next reader needs to
    # know the change rests on the harness not contradicting the release bar,
    # not on a measured failure.
    # +309 (2026-09-05): three handlers for the three ARCHIVAL claims that had
    # NO assertion — `expect-log-well-formed` (§I), `expect-secure-rerip` (§N),
    # `expect-identified` (§E) — plus a floor on `snapshot`, whose 22 sites
    # could not fail. Raised rather than split BECAUSE the split is real work
    # and this landed hours before an eight-hour unattended hardware run:
    # refactoring the script engine on the same night as the run it drives is
    # the risk this project keeps paying for. The split is TASKS.md work and
    # this number is the debt marker, recorded deliberately and not silently.
    # 3429 -> 3452. `expect-ripper-under-test` now accepts the agreed TEST
    # PIN as well as the reviewed one, and most of the growth is the comment
    # saying why: matching only PIN_UNDER_REVIEW would have failed the round-16
    # session at its first assertion, on the build both projects told the
    # operator to install. This module is still the split candidate TASKS.md
    # tracks; raised deliberately rather than split under a hardware deadline.
    # **3452 -> 3486 on 2026-09-08.** The `expect-ripper-under-test` failure
    # message now derives WHICH build to name and WHICH route can install it,
    # instead of hardcoding the reviewed pin and the in-app check. A real rig run
    # aborted at section A and was handed `--install-ripper a9aedf0` when the
    # round's agreed build is `ddc1e8c`, plus a route that cannot offer an
    # unpublished build at all. The growth is two derived branches and the
    # paragraphs recording why each exists — and it belongs in the verb, because
    # the message IS the verb's output and a failure message assembled elsewhere
    # is the split that let this one drift from the script's own header.
    # **3486 -> 3482 the same day: it SHRANK.** Replacing the inline
    # `FORK_TEST_PIN if … else PIN_UNDER_REVIEW` with a call to
    # `fork_source.pin_the_rig_should_install()` cost four lines, and the
    # ratchet's non-triviality twin refused the stale 3486 as unearned headroom
    # — correctly: a recorded count above the real one is that many lines the
    # ratchet would not notice. A ratchet may shrink, and this is what that
    # looks like.
    # **3482 -> 3557 on 2026-09-10** (log-verification race, above):
    # `_rip_log_from_disk`, which the three log-grading verbs now delegate
    # to. It ABSORBS the staleness and existence guards that were duplicated
    # across all three, so the verbs shrank; the growth is the one shared
    # reader plus the record of why grading the window's snapshot failed §I
    # of the 2026-09-09 run on a log that was correct the whole time.
    # **3557 -> 3580 on 2026-09-11** (the SECOND defect in the same verb, which
    # the entry above made reachable): `_do_expect_log_well_formed`'s track-block
    # floor is now graded against the completion footer instead of
    # unconditionally, because §I cancels during track 1 and a correct record
    # therefore carries zero completed blocks — it failed one on hardware. The
    # branch itself is five lines; the rest is the docstring's *Floors* paragraph,
    # which had to change because it asserted the old floor in prose and a
    # docstring that contradicts its own code is the defect this repo keeps
    # naming. Deliberately NOT extracted: a five-line predicate in its own module
    # would be splitting to hit a number, which the cohesion heuristic explicitly
    # is not. The long-form reasoning lives in the test, not here.
    # 3580 -> 3585 on 2026-09-14 (+5): round 18's token rename. Two call sites
    # swapped meaning (SKIPPED <-> BLOCKED) and each gained the comment saying WHICH
    # concept it now records. The lines are the explanation, not new behaviour — a
    # bare swap would have been a five-character diff that reads as a typo and
    # inverts a state's meaning in every transcript after it.
    # 3585 -> 3676 on 2026-09-14 (+91): round 18's tier scaffolding — two verb
    # handlers, the per-step prune decision, and the state they need. **The pure
    # half went to its own module** (`uiscript/tiers.py`, 97 lines): tier parsing
    # and the prune ledger are decisions, testable without a GUI, and leaving them
    # here would have added the same lines with none of that. What stays is the
    # part that genuinely belongs to the runner — dispatch, and the state a run
    # carries. Most of the +91 is the reasoning for why a pruned step is BLOCKED
    # and never SKIPPED, which is the one thing a later reader must not get wrong.
    # 3676 -> 3731 on 2026-09-14 (+55): tier 4's coercion at `_record`, the
    # `_STRUCTURAL_VERBS` constant both the prune exemption and the coercion read,
    # and `tier` clearing an inherited `needs`. **Deliberately here rather than in
    # `tiers.py`**: the coercion has to sit at the runner's single outcome
    # chokepoint or it is N verb handlers to forget, and `tiers.py` is pure by
    # design. Most of the +55 is the reason the sweep cannot prune and the reason
    # a new block inherits nothing — the edge the fork's §5.2 calls the only one
    # worth arguing about, which our own leftover state could have produced.
    # **3731 -> 3898 on 2026-09-15**: `_do_expect_derived_output` and the shared
    # `_rip_album_dir` reader. The verb is what makes acceptance sections K1 and K2
    # able to fail at all — both are graded ARCHIVAL and on 2026-09-15 both passed
    # over a folder containing none of the output they exist to prove. A handler
    # lives beside its siblings because `_execute` dispatches by name; moving one
    # out would be a second dispatch surface.
    # **3898 -> 3929 on 2026-09-17**: `expect-ripper-under-test` stops accepting
    # the reviewed pin when it is a different program from the round's test pin.
    # The branch is four lines; the rest is the measurement that forced it — a
    # 247-of-247 green acceptance session on a build that could not answer either
    # of the round's breaking changes, with this verb among the steps that passed.
    # The next reader to find "accept either" tempting needs the number, not the
    # rule.
    # **4045 -> 4011 (2026-09-24): it SHRANK.** Section A's accepted set is asked of
    # `fork_source.accepted_rig_builds`; the derivation and its history moved there.
    # **4011 -> 4029 (2026-09-24)**: everything an acceptance run makes in ONE
    # session folder (maintainer: *"stop polluting my home folder, keep this all
    # contained to 1 folder"*). `contain_in`: the run writes into the session
    # folder and builds no second bundle.
    # **4029 -> 4121 (2026-09-24, the 0.6.55 acceptance bundle)**: `expect-verification`
    # fails at once over a rip that did not finish (it waited 600 s), and
    # `screenshot` photographs only on-screen windows, main window first (the
    # headline picture was a hidden dialog at every step).
    # **4121 -> 4125**: the headline screenshot is chosen by the runner's own window
    # (identity), after the full suite showed a class-name match picking a leftover.
    # **4125 -> 4314** (2026-09-24): `run-size` (the dispatch check and its handler), `keep`, `set-drive-offset`, `expect-drive-offset` and the `(offset)` placeholder. Verb handlers live beside the other verb handlers; the pure halves are in `run_sizes.py` and `script.py`.
    # **4314 -> 4297** (2026-09-24, #37 one home per setting): down: the setting validator moved to `settings_validation.field_error`.
    # **4297 -> 4305 (2026-09-24)**: `set` calls the window's one
    # `_refresh_setting_views` after a change, so open windows follow it.
    # 4305 -> 4309 on 2026-09-25: a cyanrip step's recorded output is screened
    # (inbound_text, Critical rule #12), and why the expect-verbs copy stays raw.
    # 4309 -> 4398 on 2026-09-25: probe-ripper-wrapper moved onto a helper thread (_WrapperProbeJob); it ran on the GUI thread.
    # 4398 -> 4407 on 2026-09-26: _active_dialog counts only a VISIBLE dialog; a hidden one Qt still called active blocked `rip`.
    # 4407 -> 4420 on 2026-09-27: _forget_last_cyanrip_result, called first by every cyanrip step (TASKS D7).
    # 4420 -> 4512 on 2026-09-28: `open dependencies` probed on the GUI thread; it now starts the check on a worker and waits on this file's deadline machinery (_open_dependency_check), and `stop` records a step that was mid-wait.
    # 4512 -> 4598 on 2026-09-28: the `cyanrip` verb runs the ripper in the rips folder (`_ripper_workdir`, beside `_drive_in_offset_list`) and records it (`_job_invocation`); the 2026-09-28 Full run's relative `-D r16deemphon` wrote a commercial track outside the session folder and its logs never reached the bundle.
    # 4512 -> 4536 on 2026-09-28 (the round-28 Full run): `_coerce_script_input`, the coercer as `set` and `expect-refused` use it, logging the value it refuses through `settings_validation.log_refusal`; `expect` keeps the bare coercer, because its value is an assertion, not an input.
    # **4622 -> 4604** (2026-09-30): lowered: `expect-verification` now asks `artifact_grading.settle_state` and `report_path`, shared with the artifact verbs, instead of reading the report itself.
    # **4604 -> 4636** (2026-09-30, the round 30 Full run): the screenshot step renders OPEN windows, labelled and as INFO, when the display shows none (all seven post-rip screenshots failed with every window visible and unexposed); it belongs beside the refusal it qualifies.
    # **4636 -> 4608** (2026-09-30, the unsafe verbs removed on the maintainer's ruling): lowered: the unsafe gate and `unsafe_allowed` went; dispatch is the handler lookup alone.
    # **4608 -> 4631** (2026-09-30, round 30's D3 and S24): `_deadline_cancel` and `_cancel_deadline_work`, so a waiting verb that started a child says how to stop it, and the runner calls it on stop, on timeout and on a faulted predicate (Critical rule #9: abandoning a helper is safe only once its child is dead). It is deadline machinery and lives with it. The three verb handlers went to a new mixin, `probe_verbs.py`, not here.
    # **4631 -> 4703** (2026-10-05): `cancel-rip` stops only a rip the script's last `rip` started, and `pick-release` passes only on a held, well-formed release, read through one helper shared with `expect-identified` (2026-10-04 rig runs).
    # **4703 -> 4782** (2026-10-05, the same run): a `wait-for-rip` that runs out with the rip still reading ends the run, and a run that stops early cancels the rip its last `rip` step started (`_own_rip_running`, the predicate `cancel-rip` now shares).
    # **4782 -> 4786** (2026-10-05, the same TASKS row): `abort-if-failed` quotes the failed step's `headline()`, not its whole detail, with the comment saying why; the cut itself lives on `StepRecord`.
    # **4786 -> 4787** (2026-10-05, TASKS "Permutations the acceptance test still does not run"): the import of `PermutationVerbsMixin`. Its three handlers (section J2) went to their own mixin, `permutation_verbs.py`, and their graders to `permutation_grading.py`, not here.
    # **4787 -> 4785** (2026-10-06, ruling C1): `expect-verification`'s did-not-finish detail phrases each pass's exit through `rip_pass_exit`, two lines shorter than reading the code inline.
    # **4785 -> 4778** (2026-10-06, KDD-41 C4): lowered: `_drive_in_offset_list` moved to `offset_grading.py`, shared by `set-drive-offset` and the new `expect-offset-refusal`, whose handler is its own mixin (`offset_verbs.py`), not here.
    # **4778 -> 4780** (2026-10-06, KDD-41 C4 (b), the unknown-disc acceptance script): the import and base class of `UnknownDiscVerbsMixin`; its two handlers went to their own mixin, not here.
    # **4780 -> 4782** (2026-10-06, TASKS A4 "Fold the hardware-only checks into the closing run"): the import and base class of `AppLogVerbsMixin`; its handlers went to their own mixin, not here.
    # **4782 -> 4734** (2026-10-06, TASKS D6 "The acceptance run's overall estimate"): lowered: `_coerce_setting` and `_parse_track_spec` moved to `script_values.py`, because the estimate must read a script's settings and selections as the runner does (one reader, two callers); the start-of-run estimate call and the `estimate` property stay here, beside `start`.
    # **4734 -> 4757** (2026-10-06, KDD-42 W3): two more verb mixins in the class list, and `screenshot` drawing the walkthrough's `callout` marks (and failing a picture that misses one); the verbs themselves live in `walkthrough_verbs.py` and `burst_verbs.py`.
    # **4757 -> 4759** (2026-10-14, TASKS R10): one more verb mixin in the class list and its import; the handler lives in `pregap_verbs.py`.
    # **4765 -> 4767** (2026-10-14, integration): three branches raised this separately on the same base; merged, the module carries all of their changes, so the number is the sum of the growths each recorded above.
    # **4767 -> 4792** (2026-10-16, round 35, `overreadprobe`): the `(lasttrack)` expansion in the `cyanrip` verb and its reader, beside `(offset)`'s.
    # **4792 -> 4808** (2026-10-20): `expect-exit refused`, which asks `ripper_exit.refusal_exit_code` for the build's own refusal code (the 2026-10-20 Full run, section P2).
    # **4808 -> 4809** (2026-10-20, round 35 lap 17 S10): the build-tag latch reads only a banner line, via `ripper_identity.version_banner_in`, so a refused rip's summary is not taken as a build tag.
    # **4809 -> 4823** (2026-10-21, the timed rip, the fork's round 36 lap 1 S15): two verb mixins in the class list and their imports, the two pieces of timing state with their reset, and the one dispatch line that marks a section N/A when it has nothing to compare. The handlers live in `install_verbs.py` and `timing_verbs.py`.
    # **4809 -> 4815** (2026-10-21, TASKS P2 #4): `expect-verification`'s floor asks `verification_gates.gate_claims_ran`, since a gate with a result now says "ran — passed" or "ran — failed".
    # **-> 4829** (2026-10-21): the entries above landed together on one branch.
    # **4829 -> 4824** (2026-10-26, run A on 0.7.112): lowered: `rescan` moved to `scan_verbs.py` with the scan waits `rip` and `pick-release` now share; `rip`'s refusals became `_start_refusal`/`_press_start`, read again at the press when it waited for a scan.
    # **4829 -> 4857** (2026-10-26, run C): `expect-derived-output` waits for the report to settle and FAILs a derived verification that did not run, and `expect-verification` FAILs it too; the predicate is `artifact_grading.derived_verification_refusal`, only the deadline wiring is here.
    # **-> 4852** (2026-10-26): the entries above landed together on one branch.
    # **4829 -> 4836** (2026-10-26, section P6, the owner's paired rips of track 3): the `AccuracyVerbsMixin` in the class list and its import, and the `record-accuracy` records with their reset, beside the timings. The handlers live in `accuracy_verbs.py`.
    # **-> 4859** (2026-10-26): P6 merged onto the run A and run C fixes; the number is the merged file's line count.
    # **4859 -> 4869** (2026-11-03, TASKS R62, who cancelled a rip): `stop` and `_cancel_own_rip` name the run (`run_ended`, or `time_limit` when a `wait-for-rip` ran out), and `cancel-rip` names its step, when they call the window's Cancel.
    # **4869 -> 4882** (2026-11-03, TASKS R104): the evidence bundle's thread takes plain values read on the GUI thread, so it never holds the last reference to the runner.
    # **4882 -> 4894** (2026-11-03, the Full run's P3 transcript): `_screened` folds a ripper step's progress redraws before screening, and `_bounded_output` folds before it bounds; the fold itself lives in `inbound_text.fold_progress`.
    # **4894 -> 4909** (2026-11-03, review C7): the `(device)` expansion in the `cyanrip` verb, beside `(offset)`'s, refused when no drive is selected; the reader is `offset_grading.selected_device`, the validator `script.device_problem`.
    # **4909 -> 4911** (2026-11-03, review C5): the `DeemphasisVerbsMixin` in the class list and its import; the handler lives in `deemphasis_verbs.py`, the grade in `deemphasis_grading.py`.
    # **4911 -> 4913** (2026-11-03, review C9): the `ControlVerbsMixin` in the class list and its import; `expect-config-saved`, `expect-no-rip` and `wait-for-status` live in `control_verbs.py`.
    # **4882 -> 4884** (2026-11-03, review C3 and C4 of the 0.7.117 Full run): `RecordVerbsMixin` imported and inherited; its handlers live in `uiscript/record_verbs.py`, not here.
    # **4915 -> 4956** (2026-11-04, TASKS R123): the `cyanrip-timeout` verb and the per-run bound it sets, carried on each `_CyanripJob` so the unreapable-child check waits the same bound. It changes how the `cyanrip` verb, which lives here, kills its child, so it lives beside it.
    # **4956 -> 4981** (2026-11-04): the run's bundle carries each scripted rip's folder (`uiscript/scripted_rip_dirs.py`), so the owner's upload holds every rip's full log; the decisions live in that module, the runner only records and hands them over.
    # **4981 -> 5038** (2026-11-05, the rig's in-container cyanrip left reading after a cancel): every path that kills the `cyanrip` verb's child (stop, timeout, unreapable) also frees its drive (`_free_the_jobs_drive`, `_argv_device`), and `cyanrip_in_flight` lets the window stand aside while one runs.
    # **5038 -> 5068** (2026-11-13, each drive rips at its own read offset, the owner's rule of 2026-11-12): `set-drive-offset` / `expect-drive-offset` ask the window's `_selected_drive_offset`, and `set read_offset` goes to the offset writer, so it saves for the selected drive instead of changing a value no rip reads.
    # **5068 -> 5083** (2026-11-16, TASKS R24): the import and base class of `RipperBuildVerbsMixin` (its handler, `expect-ripper-bounds-overread`, lives in `ripper_build_verbs.py`, not here), and `expect-drive-offset <offset>`, which asserts the selected drive's own offset is a named number, beside the handler it extends; the parser is `script_values.parse_offset`.
    # **5083 -> 5092** (2026-11-23, TASKS R189): `keep` records the value it kept in `_kept`, declared and reset with the run's other per-run state, and the import and base class of `BlockVerbsMixin`; `expect-kept`, which reads it, lives in `block_verbs.py`, not here.
    # **5092 -> 5102** (2026-11-23, TASKS R188): `start` expands `run-block` lines first (the expansion is `run_block.py`, its call `block_verbs._expand_blocks`), and the report carries the test's name and blocks; the four per-run fields are declared here with the rest of the run's state.
    # **5045 -> 5047** (2026-11-25): the runner mixes in `HealthVerbsMixin` (`expect-installed`, the owner's word of 2026-11-25).
    # **5047 -> 5048** (2026-11-26, TASKS R200, the fork's round 42 lap 5 S6: the bundle a run names is kept until the next run's): the script run's bundle is a run's.
    # **5048 -> 5065** (2026-11-26, TASKS R197: a `--run-script` bundle carries its app rips' album folders): the roots and start read off the window, the scan handed to `scripted_rip_dirs.run_albums_and_records` on the bundle thread, and the two new keywords.
    # **5065 -> 5117** (2026-12-01, TASKS R253, the owner's option A with a 10-hour ceiling): `wait-for-rip` arms the ceiling and keeps the step's number as what it expects; the per-arming `_deadline_expected_s` and its one-time log line, the ran-over note on the success path, and the ceiling's history beside `MAX_RIP_WAIT_S`. All in the deadline's own code, which has one home.
    # **5117 -> 5120** (2026-12-01, TASKS R255): the import and base class of `DriveSpeedVerbsMixin` (its handlers live in `drive_speed_verbs.py`) and the run's `_drive_speed_probes`, reset with the run's other per-run state.
    # **5120 -> 5122** (2026-12-01, the owner's word that round 44 tests everything open a run can settle): the import and base class of `DriveFreeVerbsMixin` (`expect-drive-free`, in `drive_free_verbs.py`).
    # **5122 -> 5124** (2026-12-02, the owner's answers to the fork's round 44 lap 1 S17): the import and base class of `DriveStateVerbsMixin` (`record-kernel-log`, `cycle-tray`, in `drive_state_verbs.py`).
    # **5124 -> 5146** (2026-12-03, TASKS R258): `_free_reader` keeps each stopped `cyanrip` call's drive and `readers_to_release` hands them on; the run's bundle thread waits for them before packing. The wait itself is `reader_release.await_readers_before_packing`.
    # **5146 -> 5153** (2026-12-04, TASKS R260): the import and base class of `DiscSwapVerbsMixin`, the `announced` signal, its reset at start, and the `_held_back` call in dispatch; the verbs live in `disc_swap_verbs.py` and `step_holds.py`.
    # **5153 -> 5158** (2026-12-04, TASKS R263): one walk of the script gives the run's sentence and the figure the console's line is read from (`_begin_progress`).
    # **5158 -> 5162** (2026-12-04, TASKS R263): each step is put on the clock (`ended_at`) and the start's estimate recorded as numbers.
    # **5153 -> 5154** (2026-12-04, TASKS R262): the under-review failure sends the operator to Change cyanrip build…, where the build is already selected.
    # **-> 5155** (2026-12-04, r45-buttons merged with the session branch): R262's changes and R261/R264's together.
    # **-> 5164** (2026-12-04, r45-eta merged with the session branch at b4934f92): R263's changes and R261/R262/R264's together.
    # **-> 5167** (2026-12-04, TASKS R265): `record-drive-declared` and `compare-drive-declared`'s mixin joins the runner's bases and its readings reset with each run; the verbs live in `uiscript/drive_declared_verbs.py`.
    # **-> 5169** (2026-12-04, TASKS R265's decision 2): `eject-while-ripping`'s mixin joins the bases; the verb lives in `uiscript/locked_eject_verbs.py`.
    # **-> 5170** (2026-12-04, R265's X7): the console prompt of `press-eject-button` is cleared with each run.
    # 2026-12-24 (TASKS R322, what a drive does when asked for C2): +16.
    # 5508 -> 5513 (2026-12-28, TASKS R508: where the app's logs and their copies are, asked of `log_copies` or said in its one place.)
    # 5513 -> 5526 (a test cut short gets its file to send, TASKS R510)
    # 5529 -> 5531 (2026-12-29 (TASKS R523): the New release, short test and its two steps.)
    # 5561 -> 5563 (R524: the mixin for expect-file-names)
    # 5563 -> 5565 (2026-12-29 (TASKS R530, one damaged track ripped twice and compared))
    "uiscript/runner.py": 5565,  # 2026-12-28 (TASKS R165): +11, `rig-check` grades the rip this script made, not the newest on the computer.  # 2026-12-28 (TASKS R338): +19, a `cyanrip` step whose file is not there does not run, and is not graded; the lookup is `read_paths.py`.  # 2026-12-28 (TASKS R507): +13, the fork's build number kept beside its tag, and a job's lines as they come; the steps are `search_eject_verbs.py`.  # 2026-12-28 (TASKS R471): +2, why an answer is kept whole up to 32,000 characters.  # 2026-12-26 (TASKS R436, R438): +21, a run looks at its folders each tick, asks for its folder before each write and packs one that was moved; the watch is `run_folder_watch.py`.  # 2026-12-25 (TASKS R432): lowered: `open`, `ok` and `cancel` moved to `open_close_verbs.py`, which ties a `cancel` to the window its `open` showed; the dialog on top is the newest shown.  # 2026-12-24 (TASKS R419, a run whose drive has gone): +10, the mixin's import and four call sites (a step ended, before the next one, start, stop). The logic is `uiscript/drive_gone_stop.py`.  # 2026-12-19 (TASKS R388, the Full run asks for discs by what they are): +93, `pick-release <a> or <b>` and `started` (`_pick_alternatives`, and `_note_first_release` for a bundle with no `start-disc`), the picker's row accepted in one helper (`_accept_release_row`) that the loop's settle uses too, the three disc mixins imported and listed, and their reset with each run.  # 2026-12-19 (TASKS R371): +1, the `cyanrip` verb asks `run_capture` for its own slot, and both its stops cancel that slot.  # 2026-12-19 (R390): +9, the planned kill taken when a `cyanrip` step starts and carried on its job into `run_capture`.  # 2026-12-19 (R389): +5, `_fork_manifest_read`, the manifest D3 read, kept for the run and cleared at its start.  # 2026-12-16 (TASKS R49, Stop this track on cyanrip .39's --stop-track-file): +2, StopTrackVerbsMixin in the runner's bases.  # TASKS R43 (2026-12-16): +3, `CtdbSubmissionVerbsMixin` imported and listed (its verbs live in `uiscript/ctdb_submission_verbs.py`), and its last dry run reset with each run.  # TASKS R363 (2026-12-16): +22, the script console's bundle gathers its records from the one list the session's bundle uses (`run_bundle_records`) and writes the same late records (SOURCES.txt's accounting, RIPLOGS.txt, UNGRADED.txt); its own hand-written list of texts is gone. 2026-12-14 (merge of 0.7.137's harness and menus work): both, the real count after the merge. 2026-12-14 (R346): +6, the run's bundle carries WINDOWS-TO-FRONT.txt. TASKS R357 (2026-12-14): +5, `expect-log-well-formed`'s docstring and its no-signature sentence say the footer comes at the end of cyanrip's normal path, not from `atexit`. The fork's Q (2026-12-14): +17, the `cyanrip` verb's live-rip refusal lets `cyanrip-alongside` through (its mixin in `uiscript/alongside_verbs.py`, imported and listed), the job marked, and a killed probe beside a rip never frees the rip's drive; in the verb's own guard and job, their one home. The fork's O (2026-12-14): +3, `FolderFilesVerbsMixin` imported and listed, and its snapshots reset with each run (the verbs live in `uiscript/folder_files_verbs.py`). The fork's K2 and W (2026-12-14): +2, `DamagedReadVerbsMixin` imported and listed (its verbs live in `uiscript/damaged_read_verbs.py`). R353 (2026-12-14): +2, `RunNoticeMixin` imported and listed. R355 (2026-12-14): +2, `_persist` records the run's section times for the next estimate. R342 (2026-12-14): +2, the accurate stream verb's mixin imported and listed. R356 (2026-12-14) 5248 -> 5300: `wait-for-rip <s> overnight`, the one step's sixteen-hour ceiling, its reason beside `MAX_OVERNIGHT_RIP_WAIT_S`, and `rip_wait_ceiling`; in the wait's own code, its one home. R313 (2026-12-09) 5210 -> 5248: `cyanrip-timeout N planned` records the test's own kill as info, beside the step it belongs to. R270 (2026-12-05) 5188 -> 5210: every bundle carries the drive-speed history, and a run's own bundle the settings, components and diagnostics  # 2026-12-28 (TASKS R457): +3, the `speed-check` mixin and the snapshot's field for the panel's new row.
    # One job, the acceptance run's estimate, and cohesive. **299 -> 307** (2026-11-03, TASKS R109): it leaves out a section `skip-if-same-build` will mark N/A, asking the verb's own predicate (`timing_verbs.section_will_skip`).
    # **307 -> 553** (2026-12-04, TASKS R263): a section no filed run measured is priced step by step (`step_costs`), a filed figure gives way to reads it never had (`_settle_sections`), disc changes are counted as a person's time, each section keeps its own figure for the console's line, and the sentence a person reads (`describe`, a range in plain words) is split from the log's (`detail`). Still one job: the run's estimate.
    # **553 -> 562** (2026-12-04, TASKS R263): each section names why part of it has no figure (`uncounted`), for the estimate recorded as numbers.
    # **562 -> 568** (2026-12-05, TASKS R277, the owner's word to make the Full acceptance run test everything it can): `swap-disc back` is not counted as a disc change: it asks only after a swap that was counted, and nothing in a run that swaps nothing.
    "uiscript/run_estimate.py": 678,  # 2026-12-26 (TASKS R438): +3, a section is recognised by the one reader of a step's label.  # 2026-12-24 (TASKS R172, R194): the range is as wide as the speed behind it is known (`spread`) and says whose speed it is; the estimate's own job; 2026-12-19 (TASKS R388, the Full run asks for discs by what they are): +34, `next-disc` counted as a census swap, a need-gated section counted once across the loop's runs, and a rig section counted only on the disc it runs on (outside the loop), in the walk that owns the totals.  # R355 (2026-12-14): +58, real section times fed back: each section's factor applied after it settles, its seconds counted apart and named in the log, in the walk that owns the totals (the history itself is `section_history.py`).
    # 295 -> 388 on 2026-12-04, crossing the heuristic with TASKS R260: four bundles beside the single tests, each a row with its blocks named. **Kept as one module deliberately**: it is one list of pre-built tests as data, and the list is what a reader comes here to see; the blocks they cut from single tests are `derived_blocks.py`.
    # **388 -> 390** (2026-12-04, TASKS R263): each test's length is worked out (`duration_at`), with a hand note only for what the estimate cannot count (`uncounted`).
    # **390 -> 392** (2026-12-05, TASKS R277, the owner's word to make the Full acceptance run test everything it can): Full's line and the docstring name the damaged disc's re-read and the unknown disc.
    # 472 -> 479 (2026-12-29 (TASKS R523): the New release, short test and its two steps.)
    "uiscript/blocks.py": 479,  # 2026-12-19 (TASKS R388, the Full run asks for discs by what they are): +1 net, the disc loop's rows (its ask and the six parts joined into it) for the old swaps' rows, YOUR_TURNS for the new order with why.  # TASKS R137 (2026-12-16): +29, the Any drive test: four catalogue rows (its opening, the set speed on track 1, the three rips compared, its end) and ANY_DRIVE_ORDER with why each part is there, and its generated file. TASKS R362 (2026-12-16): +99, YOUR_TURNS and why X7 is last of them, the one title the Full run's "Runs, in order" line names them by (short, for Run tests' 1,100 px cap), where the opening ends, the Full run's variant of Read-speed cap, the reference-disc run the one-disc run still is (REFERENCE_RUN), the Full order built from those, and the Close the console mid-rip test's order; four catalogue rows (drivecapunattended, lockedeject, referenceback, closeconsolestart). In the catalogue, its one home. 2026-12-14 (merge of 0.7.137's cover and tags work): both, the real count after the merge. The fork's A (2026-12-14): +4, the `censusalternate` block after the census, with its reason, and in the multi-disc set. The fork's T4 and T3 (2026-12-14): +3, the `thermalcool` block after the heat soak, with its reason. R356 (2026-12-14): +5, why the census and the unknown disc now come before the damaged disc. R324 (2026-12-09): +11 for UNTITLED, the header half the "Runs, in order" line does not name; crossed with the one-disc Full acceptance run's order. One job: the catalogue of blocks and the orders joined from them; a second file would split one list from the orders read off it.
    # 497 -> 520 (2026-12-29 (TASKS R523): the New release, short test and its two steps.)
    "uiscript/prebuilt.py": 520,  # 2026-12-28 (TASKS R457): +1, the Drive setup check asks it too.  # 2026-12-23 (TASKS R413, the same inputs passed on): +6.  # 2026-12-19 (TASKS R388, the Full run asks for discs by what they are): +7, the Full and one-disc descriptions in generic words and what the loop cannot count, with why.  # TASKS R137 (2026-12-16): +13, the Any drive test on the list, with its reason. TASKS R362 (2026-12-16): +33, the Close the console mid-rip test and its reason, the Full test's new words, `run_titles` naming the person's turns as one entry, and one `uncounted` sentence shared by the two tests whose re-read of tracks 1 to 17 the estimate cannot price (R360). 2026-12-14 (merge of 0.7.137's cover and tags work): both, the real count after the merge. 2026-12-14: 402 -> 436, R290: a *when* line on each of the 22 pre-built tests, which the Guide reads. R356 (2026-12-14): +1, the order in the module docstring. R324 (2026-12-09): +10 (one for UNTITLED), the one-disc Full acceptance run on the list. Was 392.
    # 311 on 2026-12-04 (TASKS R260), a new module just past the heuristic. **Kept as one module deliberately**: one small cutting function and the table of every cut it makes, each row with its reason beside it; splitting the table from the function it feeds would leave each reason a file away from the code that applies it.
    # **311 -> 312** (2026-12-04, TASKS R265's decision 2): Read-speed cap's G2 cut as the Full acceptance run's X7, one line of the table.
    # **312 -> 415** (2026-12-05, TASKS R277, the owner's word to make the Full acceptance run test everything it can): two rows of the table, each with its reason beside it: the damaged disc's secure re-read cut as Full's N2 to N5 (its stop, wait, album and labels made Full's), and Unknown-disc acceptance's E, F and G cut as Z11 to Z13 with what asks for the disc and declines on a known one; and Z9's `swap-disc back`. Still one cutting function and its table.
    # 767 -> 776 (2026-12-29 (TASKS R523): the New release, short test and its two steps.)
    # 776 -> 779 (2026-12-29 (TASKS R530, one damaged track ripped twice and compared))
    "uiscript/derived_blocks.py": 779,  # 2026-12-28 (TASKS R507): +14, X8's cuts and the check that its disc is in.  # 2026-12-19 (TASKS R388, the Full run asks for discs by what they are): +202, the disc loop's cuts (its census section, the unknown, damaged and secure re-read parts, each section opened by its gate, N3 and N6 cut twice from one section through `Cut.replace`), the gate lines and why each is there, the rig gates on the drive tests, `started` for the reference release, and `COMPOSED` with `compose`, which join the loop's one run; one table of cuts, its one home.  # 2026-12-16 (TASKS R49, Stop this track on cyanrip .39's --stop-track-file): +10, Z18's cut (the secure re-read test's E2) with why it sits after N4, and its two names in the Full run.  # TASKS R43 (2026-12-16): +7, N3 of the damaged disc ends with `ctdb-submission-dry-run refused` and a `log` line saying why (the acceptance's step 2), in the cut that already appends its `expect-verification`.  # TASKS R362 (2026-12-16): +63, the Full run's Read-speed cap less X7 and X7 cut alone (two rows of the table, with the reference release asked again before X7), N5's debug logging left on with its reason, and the census, Z9 and Z10 cuts' comments for the new order. TASKS R360 (2026-12-16): +34, N3 rips tracks 1 to 17 with a three-hour wait under the ordinary ceiling, its reason (both runs that never finished, the measured rounds, why three hours) beside the cut, and the one `log` line it says in the transcript. The fork's K2 and W (2026-12-14): +4, Read-speed cap, damaged disc's D2 and D3 cut as Z15 and Z16, two rows of the table with their reason. R356 (2026-12-14): +18, the reference disc named once for every swap that asks for it, and the census and N3 cuts reworded for the new order and the overnight wait.
    # **4757 -> 4765** (2026-10-14, the fork's round 32 lap 9 S9): the `cyanrip` verb expands the identity placeholders and records what one could not send beside the argv (`_CyanripJob.note`, `_job_invocation`).
    # **318 -> 339** (2026-09-24): `(offset)` and the one preflight view of it, shared by the runner and the committed-script sweeps.
    # **339 -> 345** (2026-09-25): the passthrough sanitiser refuses every line break, via the shared definition.
    # **345 -> 348** (2026-09-25, the property-test batches): `raw_tail` is cut from the source text, so a quoted verb cannot corrupt it.
    # **348 -> 332** (2026-09-30, the unsafe verbs removed on the maintainer's ruling): lowered: `Step.unsafe` and `uses_unsafe` went.
    # **332 -> 387** (2026-10-14, the fork's round 32 lap 9 S9): `(consumer)` and `(diagnostics)` beside `(offset)`, with the one preflight view of all three; the docstring records why a script cannot type the version.
    # **387 -> 401** (2026-10-16, round 35, `overreadprobe`): `LAST_TRACK_PLACEHOLDER` and its expander, beside the offset's.
    # **401 -> 408** (2026-10-19, TASKS R30): `(diagnostics)` goes through the same gate as the rip argv and notes the omission, as `(consumer)` does.
    # **408 -> 434** (2026-11-03, review C7): `DEVICE_PLACEHOLDER`, its expander and `device_problem`, beside the offset's, and the preflight view expanding it.
    # **437 -> 443** (2026-12-03, our round 44 lap 4 S10): `expand_identity` hands its result to `gated_flags.expand_gated_flags` (`(lock-tray)`, `(read-c2)`), and the sanitiser refuses `--read-c2` without `--diagnostics` (`drive_flags_args.read_c2_problem`); both live in their own modules.
    "uiscript/script.py": 443,  # 434 -> 437 (2026-11-11): MAX_LINES rose to 4000 with its reason beside it, when the Full run passed 2000 lines
    # +38 on 2026-09-04: the `expect-rip-complete` entry. This module IS the
    # closed vocabulary and its own docstring calls it the security boundary,
    # so a verb declared anywhere else would defeat the file. The comment is
    # most of the addition and stays with the entry it justifies.
    # +81 (2026-09-05): the three verb registrations for the handlers above.
    # Each carries its "why this verb exists" comment, which is the file's
    # established shape and the reason it is long.
    # **671 -> 713 on 2026-09-15**: the `expect-derived-output` entry. This table is
    # the security boundary — the parser refuses anything not in it — so a verb
    # cannot live anywhere else, and the growth is the comment explaining why
    # `expect-rip-complete` could not state this claim (cyanrip is always invoked
    # `-o flac`, so its log is identical whether our transcode ran or not).
    # **759 -> 801** (2026-09-24): four verbs, `run-size`, `keep`, `set-drive-offset` and `expect-drive-offset`. The table is the vocabulary's security boundary, so a verb is an entry here by design.
    # 801 -> 803 on 2026-09-28: the `cyanrip` verb's help names the folder it runs in.
    # **803 -> 811** (2026-09-30): `UNSAFE_VERBS` and `UNSAFE_VERBS_BUILT`, derived from the verb table so every place that offers the opt-in reads one fact.
    # **811 -> 862** (2026-09-30): six verb declarations for grading what a rip left (`expect-album-audit`, `-accuraterip`, `-ctdb`, `-tags`, `-cover-art`, `track-title`); help lives beside the verb.
    # 811 was recorded with: "+46: the expect-verification declaration; verb help lives beside the verb so the console reference cannot drift from it,".
    # **862 -> 834** (2026-09-30, the unsafe verbs removed on the maintainer's ruling): lowered: `eval`, `call`, the `unsafe` field and `UNSAFE_VERBS`/`UNSAFE_VERBS_BUILT` went.
    # **834 -> 863** (2026-09-30, round 30): three verb declarations, `expect-newest-pair` (D3), `expect-found-offset` and `cache-probe` (the fork's lap 3 S24). The table is the vocabulary's security boundary, so a verb is an entry here by design.
    # **863 -> 874** (2026-10-05): the `wait-for-rip` and `cancel-rip` help says a run that ends early cancels its rip, and `abort`'s no longer claims to be the only verb that ends one.
    # **874 -> 901** (2026-10-05, section J2): three verb declarations, `set-library-scratch`, `expect-library-move` and `expect-rip-argv`, with the comment saying why the first must be a verb. The table is the vocabulary's security boundary, so a verb is an entry here by design.
    # **901 -> 915** (2026-10-06, KDD-41 C4): the `expect-offset-refusal` declaration. The table is the vocabulary's security boundary, so a verb is an entry here by design; its handler is a new mixin, `offset_verbs.py`.
    # **915 -> 933** (2026-10-06, KDD-41 C4 (b), the unknown-disc acceptance script): the `expect-unidentified` and `expect-unknown-record` declarations; the handlers are a new mixin, `unknown_disc_verbs.py`.
    # **933 -> 953** (2026-10-06, TASKS A4 "Fold the hardware-only checks into the closing run"): the `app-log` and `sigterm-world` declarations; the handlers are a new mixin, `applog_verbs.py`.
    # **953 -> 964** (2026-10-06, TASKS D6 "The acceptance run's overall estimate"): the `run-estimate` declaration; the handler is a new mixin, `estimate_verbs.py`.
    # **964 -> 966** (2026-10-06, the maintainer's narrowing of the acceptance grader): `expect-album-audit`'s help says which one warning it expects, and on which build.
    # **966 -> 983** (2026-10-06, KDD-42 W3): the `callout` and `record` rows, the vocabulary's one home.
    # **983 -> 984** (2026-10-07, KDD-42 W6): `open getting-started`, so the walkthrough script can reach the guide like any other dialog.
    # **984 -> 995** (2026-10-14, TASKS R10): the `expect-pregaps-agree` declaration, the one grader that reads a whole run rather than one rip. The table is the vocabulary's security boundary, so a verb is an entry here by design.
    # **995 -> 997** (2026-10-14, integration): three branches raised this separately on the same base; merged, the module carries all of their changes, so the number is the sum of the growths each recorded above.
    # **997 -> 998** (2026-10-16, round 35, `overreadprobe`): the `cyanrip` verb's help names `(lasttrack)`.
    # **998 -> 999** (2026-10-20): the `refused` word in `expect-exit`'s help line.
    # **999 -> 1045** (2026-10-21, the timed rip): the `install-ripper`, `skip-if-same-build`, `record-timing` and `compare-timings` declarations, and the module docstring naming `install-ripper` as the one argued exception to "no verb installs a dependency". The table is the vocabulary's security boundary, so a verb is an entry here by design.
    # **1045 -> 1046** (2026-10-26, run A on 0.7.112): `expect-tags`' help says it compares with the table as it was when the rip started (its record), not as it is now; one more wrapped line.
    # **1046 -> 1059** (2026-10-26, run A on 0.7.112): `rescan` and `rip` say they wait for the scan, and `pick-release` that it never answers a superseded scan's picker; two entries move from one line to the wrapped form.
    # **1045 -> 1047** (2026-10-26, run C): the help of `expect-derived-output` and `expect-verification` says each now fails a derived verification that did not run.
    # **-> 1061** (2026-10-26): the entries above landed together on one branch.
    # **1045 -> 1066** (2026-10-26, section P6): the `record-accuracy` and `compare-accuracy` declarations, after the timing verbs. The table is the vocabulary's security boundary, so a verb is an entry here by design; the handlers are a new mixin, `accuracy_verbs.py`.
    # **-> 1082** (2026-10-26): P6 merged onto the run A and run C fixes; the number is the merged file's line count.
    # **1082 -> 1083** (2026-11-03, review C7): the `cyanrip` verb's help names `(device)`.
    # **1083 -> 1096** (2026-11-03, review C5): the `expect-deemphasis-pair` declaration, section P3's grade. The table is the vocabulary's security boundary, so a verb is an entry here by design; the handler is a new mixin, `deemphasis_verbs.py`.
    # **1096 -> 1121** (2026-11-03, review C9): the `expect-config-saved`, `wait-for-status` and `expect-no-rip` declarations, which let sections D2, H2 and the unknown-disc run's G assert what a user's press did. The table is the vocabulary's security boundary, so a verb is an entry here by design; the handlers are a new mixin, `control_verbs.py`.
    # **1082 -> 1090** (2026-11-03, review C3 of the 0.7.117 Full run): the `expect-read-offset` declaration, beside `expect-ctdb`. The table is the vocabulary's security boundary, so a verb is an entry here.
    # **1090 -> 1098** (2026-11-03, review C4): the `expect-derived-files` declaration, beside `expect-read-offset`.
    # **1137 -> 1162** (2026-11-04, TASKS R123): the `compare-conditions` and `cyanrip-timeout` declarations, and `record-accuracy`'s optional folder. The table is the vocabulary's security boundary, so a verb is an entry here by design.
    # **1162 -> 1170** (2026-11-11, round 39's G3): the `expect-track-records` declaration, beside `expect-read-offset`.
    # **1170 -> 1172** (2026-11-11, round 39's G2, TASKS R138): `expect-track-records` names the AccurateRip v2 check of repaired tracks it now makes; the grading is `uiscript/repair_accuraterip_grading.py`.
    # **1172 -> 1191** (2026-11-16, TASKS R24): the `expect-ripper-bounds-overread` declaration, beside `expect-ripper-under-test`, and `expect-drive-offset`'s optional offset. The table is the vocabulary's security boundary, so a verb is an entry here.
    # **1191 -> 1194** (2026-11-16, TASKS R59 (a)): `expect-album-audit`'s help names the second warning it expects, a ripping-error tally placed on replaced reads.
    # **1194 -> 1205** (2026-11-23, TASKS R189): the `expect-kept` declaration, beside `keep`, whose value it checks. The table is the vocabulary's security boundary, so a verb is an entry here.
    # **1205 -> 1226** (2026-11-23, TASKS R188): the `run-block` and `expect-repeats` declarations, beside `compare-accuracy`, whose labels they share.
    # **1226 -> 1239** (2026-11-25): the `expect-installed` entry: the vocabulary is the security boundary, so every verb is one entry here.
    # **1239 -> 1256** (2026-12-01, TASKS R255): `record-drive-speed` and `compare-drive-speed`, two entries of the one verb table, which is their home.
    # **1256 -> 1264** (2026-12-01, the same word): `expect-drive-free`, one entry of the verb table.
    # **1264 -> 1278** (2026-12-02, the same answers): `record-kernel-log` and `cycle-tray`, two entries of the verb table.
    # **1278 -> 1282** (2026-12-03, our round 44 lap 4 S10): the `cyanrip` verb names `(lock-tray)` and `(read-c2)`, and `cycle-tray` takes `held-is-measured`.
    # **1282 -> 1311** (2026-12-04, TASKS R260): `swap-disc` and `skip-rest-if-failed`, two entries of the verb table, and the docstring's second argued exception (the tray opens for a swap).
    # **1311 -> 1332** (2026-12-04, TASKS R265): `record-drive-declared` and `compare-drive-declared`, two entries of the verb table.
    # **1332 -> 1349** (2026-12-04, R265's decision 2): `eject-while-ripping`, one entry of the verb table, and the docstring's third argued exception.
    # **1349 -> 1360** (2026-12-04, R265's X7): `press-eject-button`, one entry of the verb table, and the docstring's third exception naming both verbs.
    # **1360 -> 1362** (2026-12-04, TASKS R267): both X7 verbs' help says they wait for the rip's own Tray lock: row to say held.
    # **1362 -> 1377** (2026-12-05, TASKS R277, the owner's word to make the Full acceptance run test everything it can): `decline-if-known`, one entry of the verb table, and `swap-disc`'s help naming `optional` and `back`.
    # 1627 -> 1648 (2026-12-29 (TASKS R523): the New release, short test and its two steps.)
    # 1653 -> 1663 (R524: the verb expect-file-names)
    # 1663 -> 1675 (2026-12-29 (TASKS R530, one damaged track ripped twice and compared))
    "uiscript/verbs.py": 1675,  # 2026-12-28 (TASKS R165): +2, which rip `rig-check` grades.  # 2026-12-28 (TASKS R338): +3, what a `cyanrip` step does with a file that is not there as typed.  # 2026-12-28 (TASKS R507): +38, four entries of the verb table and the docstring; a table of the language, kept whole.  # 2026-12-25 (TASKS R432): +7, the `settle-scan` entry; a table of the language, kept whole.  # 2026-12-24 (TASKS R419, a run whose drive has gone): +1, `abort` says a missing drive can end a run too.  # 2026-12-21 (TASKS R402): +1, `press-eject-button` says it reports what the rip's own record shows of the tray and the lock.  # 2026-12-20 (TASKS R397): +1, `record-accuracy` says a log with no build or no audio track is prevented, not an error.  # 2026-12-20 (TASKS R396): +4, `swap-disc` and `next-disc` say what they answer for a disc put back to end them.  # 2026-12-19 (TASKS R388, the Full run asks for discs by what they are): +63, `start-disc`, `next-disc`, `classify-disc`, `if-disc`, `disc-needs`, `expect-recordable-disc` and `expect-disc-set`, seven entries of the verb table, and `pick-release`'s `or` and `started`; less `decline-if-known`, retired.  # 2026-12-19 (R389): +2, `expect-deemphasis-pair` says a build our record lacks is placed by the manifest `expect-newest-pair` read.  # 2026-12-16 (TASKS R49, Stop this track on cyanrip .39's --stop-track-file): +23, `stop-track` and `expect-stopped-on-request`, each with its help.  # 2026-12-16 (merge of R314-R316 and R292, R225, R137 into 0.7.138): the real count after the merge, R292's `expect-installed setup` beside R374's `sigterm-world` wording.  # TASKS R43 (2026-12-16): +22, `ctdb-submission-dry-run` and `expect-ctdb-submission`, two entries of the verb table, and the comment saying neither can send.  # TASKS R357 (2026-12-14): +3, the comment above `expect-log-well-formed` says the same. The fork's Q (2026-12-14): +11, `cyanrip-alongside`, one entry of the verb table. The fork's A (2026-12-14): +4, `swap-disc`'s help names `again`. The fork's O (2026-12-14): +18, `record-folder-files` and `compare-folder-files`, two entries of the verb table. The fork's K2 and W (2026-12-14): +22, `compare-c2-positions` and `record-read-stalls`, two entries of the verb table. R342 (2026-12-14): +11, `record-accurate-stream` and `(measure-accurate-stream)` in the cyanrip verb's help. R356 (2026-12-14): +3, the `overnight` word's help. R313 (2026-12-09): +3, the `planned` word's help. Merged 2026-12-07 with TASKS R310: +2, `expect-installed drive-setup`  # 2026-12-28 (TASKS R457): +9, `speed-check`.
    # **984 -> 986** (2026-10-14, the fork's round 32 lap 9 S9): the `cyanrip` verb's description names its three placeholders, so the generated script-language page does too.
    # 316 lines on arrival (2026-09-25). **One job, kept as one module**: decide
    # whether a release's attestation proves the download was built by our
    # release workflow. It is the only module that imports `sigstore` (Critical
    # rule #1), so the trust-root refresh lives beside the check that consumes it —
    # splitting them would make two sigstore-importing modules for one adapter. The
    # length is mostly the docstrings saying what the check does NOT prove.
    "update_attestation.py": 316,
    # **304 -> 358** (2026-09-25): step 3a, the build-attestation gate — fetch the
    # bundle capped, refuse when missing, oversized, refused or not checked, each
    # with its own message — plus starting the trust-root refresh before the
    # download. It belongs here: it is a step of this pipeline, between the checksum
    # and the swap, and must run on its `.part` file before `replace`.
    # **358 -> 407** (2026-10-26, the claude-code-skills review, item 2.3): the two
    # downgrade refusals, by the version asked for and by the version the file was
    # built as. The rules live in the new `update_version_guard.py`; what stays here
    # is the fetch of the attested commit's version file and the refusal, which are
    # steps of this pipeline between the attestation and the swap, on its `.part`.
    # **407 -> 371** (2026-11-25, TASKS R239): the dormant minisign gate and its
    # sidecar cap removed, signing never having been armed (KDD-37 D9).
    "update_install.py": 371,
    # **521 -> 530** (2026-09-24): Accurip 450 is ONE frame, not a pressing. The banner and the CTDB reconciliation say what matched.
    # **530 -> 531** (2026-09-24, the sweep that retired the old ripper's name): comments now name the old ripper by its role rather than its name, which reflowed a few lines.
    # **531 -> 593** (2026-09-28, the Full run's track 3): `reread_supersedes`, which read of a track to keep, beside the AccurateRip predicate it is built on; most of it is the docstring giving the order and the run that set it.
    # **593 -> 613** (2026-10-05): `track_has_unverified_skips`, the shared rule for a track whose reads paranoia could not all verify and AccurateRip did not confirm (2026-10-04 rig run, track 18).
    # **613 -> 653** (2026-10-06, round 30's closing run): `_unconverged_clause`, so the headline names a track AccurateRip did not verify whose re-reads also did not converge; the verdict owns its wording.
    # **653 -> 674** (2026-10-14, TASKS P1 #1, the disc ripped against the disc looked up): `apply_downgrades`, the ONE assembly of a downgraded trust headline, which the window's banner and the report's verdict both call (it was inline in `rip_progress`, which shrank by the same amount).
    # **674 -> 706** (2026-10-19, P1): `accuraterip_rejected_count`, the one count of tracks AccurateRip compared and did not verify, beside `accuraterip_counts`, which it complements.
    # **706 -> 735** (2026-10-19, P4): `recount_accuraterip_summary`, the ripper's first-pass "N/M tracks ripped accurately" recounted from the tracks shipped, beside the other AccurateRip counts.
    # **735 -> 791** (2026-10-20, the owner's word "yes, read twice by default"): the named 'reads agree' verdict and an amber headline when a track's reads disagree on a disc nothing matched.
    # **791 -> 826** (2026-10-21, TASKS R13): the verdict counts audio tracks only and names the data tracks it left out. The counting itself went to its own module, `data_tracks.py`; what stays is the verdict's use of it.
    # **791 -> 891** `tracks_differing_from_entry` and `differing_tracks_phrase` (the owner's known-fixes list, 2026-10-21, item 12): a disc AccurateRip holds names its failing tracks as differing from the entry, in the headline and the CTDB reconciliation line, instead of "not in the database"; the verdict owns its wording, and the helpers need `accuraterip_state` and `track_accuraterip_partial`, both defined here.
    # **-> 926** (2026-10-21): the entries above landed together on one branch.
    # **926 -> 962** (2026-10-26, section P6): `track_accuraterip_state`, the one summary of a track's two AccurateRip columns, beside the per-column `accuraterip_state` it ranks, so the paired-rip tally counts "verified" by the verdict's own word.
    # **926 -> 962** (2026-10-26, the owner's EAC-parity plan of record, row 8): `track_accuraterip_contradiction` and its two values, the one predicate every surface asks before printing a clean word over a track; `accuraterip_rejected_count` now counts with it. It needs `accuraterip_state` and `track_accuraterip_partial`, both defined here; the words for it live in `track_proof.py`.
    # **-> 998** (2026-10-26): the two 962 entries above landed together on one branch.
    # **998 -> 1024** (2026-11-03, TASKS R112, review A1/A2/B1 of that day's Full run: one verdict for a track AccurateRip contradicts, on every surface): `accuraterip_contradictions`, the rip-level form of the one predicate, and the banner says WRONG for a one-frame match.
    "verdict.py": 1086,  # 2026-12-28 (TASKS R478): +21, which of the errors cyanrip counted the sound could be wrong for.  # 2026-12-28 (R474): +21, a neutral headline names the read errors cyanrip counted. Before: 2026-12-16 (R372): +20, the headline names a stop on request as the person's choice, never as reads that failed to agree.
    # +24 on 2026-09-04: the secure-re-read branch that defers to the parser,
    # plus the comment recording the bundle measurement that produced it. The
    # line-classification loop is one cohesive read of the ripper's output.
    # **3309 -> 3413 on 2026-09-10** (log-verification race, above):
    # `_await_ripper_log` and `abandon_log_wait`. The wait belongs to the
    # worker because the worker is the only thing that knows whether its
    # read loop reached EOF — the fact the whole fix turns on — and it must
    # run off the GUI thread. The pure bounded wait itself is its own module
    # (`ripper_log_settle.py`); what is here is the budget, the announcement
    # and the interrupt.
    # **3413 -> 3463 (2026-09-24, the 0.6.55 acceptance bundle)**: a ripper killed by a signal
    # Platterpus did not send is explained (`ripper_exit`); the worker is the only
    # place that knows whether it sent one, so `_we_stopped_ripper` lives here.
    # **3463 -> 3462 (2026-09-24, round 26 lap 4)**: finished tracks are read through the parser, so its own copy of the pattern is gone.
    # **3462 -> 3464** (2026-09-24, the sweep that retired the old ripper's name): comments now name the old ripper by its role rather than its name, which reflowed a few lines.
    # 3464 -> 3490 on 2026-09-25: every pipe line is screened once (`_screen`), for
    # the log pane and the record, and the capture ends with what screening changed.
    # The screen itself lives in inbound_text; this is the wiring and its reasons.
    # **3490 -> 3523** (2026-09-27, TASKS the `-j` rows): each album pass's `-j` record path is read off the argv as spawned and the directory it ran in, and exposed for the report bundle. The worker is the only place that holds both; the argv reader is `diagnostics_record.py`. Nothing is moved.
    # **3523 -> 3586** (2026-09-28, the Full run's track 3): the auto-fix asks `verdict.reread_supersedes` instead of convergence alone, so it is handed the first pass's parsed tracks, records why a re-read was kept, says so in its log line and addendum row, and its docstrings describe the new rule.
    # **3586 -> 3611** (2026-09-28, the round-28 Full run): the secure re-read verdict diagnostic is graded by its direction (warning when the reads never agreed) and names its track, with why the progress lines' track is the verdict's. The worker is the only place that sees both lines in stream order.
    # **3523 -> 3531** (2026-09-28, `-Z` that `-r` cannot satisfy): the ladder and the instability auto-fix ask `recovery_secure_rerip_ceiling` instead of `secure_rerip_matches or MAX_SECURE_REREP`; the decision lives in `read_speed_ladder.py`, only the calls and their comments are here.
    # **3619 -> 3621** (2026-09-28, round 29 lap 1 S37-S39: the fork's proposed repeat-limit wording, `Done; (repeat limit of %i reads reached; at most %i reads agreed)`): the verdict-grading comment names both wordings, and "four verdicts whose reads never agreed" now says they hit the repeat limit.
    # **3621 -> 3630 (2026-09-30)**: the `-Z` fallback prefix for `.19`'s two new
    # `-Z`/`-r` refusals, with the measurement behind it (2 of the contract's 539 rows).
    # **3630 -> 3632 (2026-09-30, round 30 lap 1)**: the `-Z` prefix comment says the
    # inventory now lists both refusals, and why the prefix stays.
    # **3632 -> 3694** (2026-10-05): `_record_unfinished_refix`: a securing pass that was stopped keeps the verdicts it reached, which a cancel used to discard with the temp folder (2026-10-04 rig run, tracks 12-17).
    # **3694 -> 3733** (2026-10-05): the cancel-path log wait covers the read in hand (`READER_TERM_GRACE_S`), in one function (`cancelled_log_wait_s`) the acceptance script's cancel sections are held to, and a stopped securing pass whose log never settles keeps the verdicts it wrote whole, with why that is safe; the real 2026-10-04 case never settles inside any wait.
    # **3733 -> 3762** (2026-10-05): `_keep_securing_pass_log`, which copies the securing pass's own ripper log beside the album's before its temp folder is deleted (the 2026-10-04 run's cancelled pass left no record).
    # **3762 -> 3830** (2026-10-05): the up-front time estimate in the plan and the log, and shown as the ETA until the live one has measured enough (`_make_estimate`, `_early_estimate_text`; operator, 2026-10-05).
    # **3830 -> 3853** (2026-10-05, TASKS.md, *Found while integrating*, item 1): `reread_agreements`, the re-rip's own count of agreeing reads for every re-read track with a verdict, swapped in or not, recorded at both places a re-read verdict is recorded.
    # **3853 -> 3923** (2026-10-05, the fork's round 30 lap 9 S29): `_is_progress_redraw`, the one answer to "is this line a redraw?", beside the patterns it reads, so a track's outcome line is no longer left out of the capture; `_capture_line` routes a line by it for both the capture and the log pane's throttle. The run bookkeeping went to a NEW focused module, `redraw_run.py`; what is here is the predicate, the routing and their reasons. +70, the lines added.
    # **3923 -> 3990** (2026-10-05, the fork's round 30 lap 9 S27): the ladder asks `ladder_trigger.judge_step_down` instead of `success and had_read_errors`, and logs why a pass did or did not step; `_log_fingerprint` tells a log this pass wrote from one an earlier pass left, which only the worker can read; and the two `success`-keyed sites after the loop (the securing pass, `finished`) say why they stay keyed on exit 0. The predicate lives in `ladder_trigger.py`.
    # **3990 -> 4031** (2026-10-05, the fork's round 30 lap 9 S28): `_signal_stop` records what its one SIGTERM reached, and `stop_signal_reach()` hands it to the window while that process is unreaped. The worker is the only place that knows which process it signalled.
    # **4031 -> 4066** (2026-10-05, the fork's round 30 lap 9 S28, the reap's door): `_reap_ripper` waits out `READER_TERM_GRACE_S` after our own SIGTERM and then SIGKILLs alone, instead of sending a native cyanrip its second SIGTERM 15 s after the read loop broke; the docstring says why and what it costs behind the wrapper.
    # **4066 -> 4101** (2026-10-06, ruling C1, KDD-41): the securing pass runs after an exit-1 pass that finished. The gate and the plan went to a NEW focused module, `securing_pass.py` (the old inline block, -79 lines, left); what is here is `_run_securing_pass` (records the plan, says a refusal, keeps the album pass's failure hint), one exit-code field per pass with `securing_pass_started` / `securing_pass_exit_code`, the securing pass's labelled errors, and the per-pass reset of `log_is_this_passes`.
    # **4101 -> 4125** (2026-10-06, W6): the worker keeps the last album pass's `-j` record path and reads it, on its own thread, after the log wait and on the start-failure exit, exposing `ripper_ending`. The reading itself is the new focused module `ripper_ending.py`; the worker is the only place that knows which record is the last album pass's and when it is safe to read.
    # **4125 -> 4128** (2026-10-06, the lead-in sweep's finding, TASKS *Found while integrating* item 4): `_CYANRIP_ETA_VALUE`'s blanks
    # after `m` moved inside its group (no two `\s*` side by side), and why.
    # **4128 -> 4134** (2026-10-06, round 30's closing run: a head-only cut of a tool's output, swept): two log records quote a ripper percentage head and tail, counted.
    # **4134 -> 4197** (2026-10-14, TASKS R9): the securing pass's record is remembered where the pass is spawned and kept before its temp folder is deleted. The copy and every reason live in `record_fate.py`; what stays is the call in the `finally` that owns the folder, the two attributes and the property the report reads.
    # **4197 -> 4203** (2026-10-14, integration): three branches raised this separately on the same base; merged, the module carries all of their changes, so the number is the sum of the growths each recorded above.
    # **4203 -> 4217** (2026-10-16, TASKS R20): the worker reads each track's two ISRCs from the album pass's `-j` record beside `ripper_ending`, at the same two moments, and exposes `isrc_reading`. The parsing is `isrc_provenance.py`; only the worker knows which record is the album pass's and when it is safe to read.
    # **4217 -> 4232** (2026-10-16, TASKS R14): the app log's copy of a run of progress redraws goes through `redraw_run.LoggedRun` (first, a checkpoint every 10 s, last, and a counted marker) instead of one `log.debug` per throttled tick, and the run is flushed when any other line arrives and when the stream ends. The collapsing is `redraw_run.py`; the worker is the one place the stream is read.
    # **4232 -> 4238** (2026-10-16, TASKS R20 part 2, round 35): `prefer_disc_isrc` on the rip parameters and both calls.
    # **4238 -> 4239** (2026-10-19, TASKS D2, `disallow_any_generics` retired): the `report_types` import its records are now typed by.
    # **4239 -> 4284** (2026-10-20, the owner's word "yes, read twice by default"): the second read's log lines, status wording and report field.
    # **4284 -> 4307** (2026-10-20, round 35, the fork's exit classes from release 36): the album pass's build tag kept off the handle, its property, and the failed-exit sentence asked of `ripper_exit_class.explain_failed_exit`; the wording lives there.
    # **4307 -> 4162** SHRANK (2026-10-21): the diagnostic-line matcher moved to `ripper_error_lines.py` so the log parser shares it.
    # **4307 -> 4425** (2026-10-21, TASKS R7, the verified-read chase): `_rip_once` keeps a chase read's exit status off the securing pass's field (`verified_reread`), `_auto_fix_tracks` calls the chase before the unstable list and the addendum, and `_chase_verified_reads` / `_read_once_for_chase` apply what it kept. The decision is `verified_read_chase.py` and the loop `workers/verified_read_run.py`; only the worker owns `_rip_once` and the swap records.
    # **-> 4280** (2026-10-21): the entries above landed together on one branch.
    # **4280 -> 4324** (2026-10-26, run B of the 0.7.112 Full runs): `_record_unfinished_refix` swaps in a stopped securing pass's finished, AccurateRip-verified re-read and records why each other track was not, and its call passes the swap's inputs. The decision, the file-whole check and the sentence are `unfinished_refix.py`; only the worker owns the swap and its records.
    # **4324 -> 4327** (2026-10-29, TASKS R95): the speed lock engages on an unknown answer too, with the reason beside it.
    # **4327 -> 4338** (2026-11-03, TASKS R65): `_record_unfinished_refix` adds a stopped pass's finished, unconverged, unreplaced tracks to the unstable list, so `read_speed.unstable_tracks` agrees with the verdict after the AccurateRip trigger too.
    # **4338 -> 4341** (2026-11-03, TASKS R112, review A1/A2/B1 of that day's Full run: one verdict for a track AccurateRip contradicts, on every surface): the addendum row carries the predicate's answer for the read that shipped.
    # **4338 -> 4348** (2026-11-03, review B4): `securing_pass_paranoia_counts`: the kept securing log is parsed where it is copied, on the worker's thread, so the report can carry that run's own counters.
    # **4348 -> 4370** (2026-11-03, review C10): `_space_refusal`, the free-space check before anything spawns, on the worker's thread so a stalled mount cannot freeze the window; the floor itself is `disk_space.py`, and `RipParameters.output_format` carries the derived format to it.
    # **4373 -> 4382** (2026-11-03, the owner's word for 0.7.119, "do 1 - 4 as recommended", item 3): `_write_refusal`, the output-folder writability check before anything spawns, on the worker's thread beside `_space_refusal` and asked first; the check itself is the new focused module `output_writable.py`.
    # **4382 -> 4455** (2026-11-11, round 39 G1, the chase on Archival Exact's album pass, TASKS R7's open item): `_chase_after_album_pass` and its call behind the securing pass's gate, the `after` handed to `_chase_verified_reads`, the chase log appended on a second chase, and the sidecar writer accumulating a rip's swap rows. The entries, the loop and the merge are `verified_read_run.album_pass_entries`, `chase_tracks` and `rip_addendum.merged_rows`; only the worker owns its records and its files.
    # **4455 -> 4470** (same day, TASKS R49; 4470 once its imports were merged): the securing pass's time limit computed (`securing_time_limit.securing_pass_time_limit`), said in the log, and handed through `_rip_once` to the backend.
    # **4470 -> 4480** (2026-11-11, round 39, `.31`): `_rip_once` asks for `.31`'s rule on the securing pass alone, with `-Z`; why there and why 2 is `reread_until_accuraterip_args.py`.
    # **4480 -> 4490** (2026-11-11, round 39 lap 1 S10): `_read_once_for_chase` keeps each chase read's `-j` record before the chase deletes its folder, and names it for the rip's bundle; the copy is `chase_record_keep.py`'s.
    # **4490 -> 4484** (2026-11-12, the fork's round 39 lap 3 S15): down: `_rip_once` asks `confidence_for_pass` for every `-Z` pass in one line, where it computed the securing pass's case in five.
    # **4484 -> 4485** (2026-11-16, TASKS R88): the name of a file we write beside one cyanrip named is now built through `sibling_names`, the one place the before-Start name-length check reads its margin from: one import.
    # **4485 -> 4491** (2026-11-25): R193: the progress line's `rest of rip read once` clause, read into the same `eta` group.
    # **4491 -> 4498** (2026-11-25, TASKS R226, the fork's PP-14: the addendum carries a time): the swap row takes the re-rip log's `Kept read began:` when the parser read it as an instant.
    # **4498 -> 4516** (2026-11-30, TASKS R251, the fork's round 43 lap 5 S13): the securing pass's `finally` asks whether the drive is released before collecting the log and record and clearing the folder, and keeps the folder when it is not; the wait itself is `reader_release.py`.
    # **4516 -> 4551** (2026-12-03, TASKS R160): the album and securing passes' records read whole on this thread, at the moments their endings are, and the `ripper_diagnostics` property; the reader is `record_embed.py`.
    # **4516 -> 4545** (2026-12-03, our round 44 lap 4 S9: `.37`'s reworded lines read in both forms): the stop notice read in both forms and quoted as printed, S20's open-failure cause appended to the hint, the new warnings recorded, and the overwrite refusal handed to `explain_failed_exit`; the classing is `ripper_line_wordings.py`'s, and only the worker holds the stream.
    # **-> 4580** (2026-12-03): the round 44 branches' changes to this module, merged.
    # **4580 -> 4606** (2026-12-03, our round 44 lap 4 S10): `RipParameters.overwrite_existing`, the person's Replace; `_rip_once` hands it, and the tray lock on every pass, to the backend; the album pass asks `overwrite_on_album_pass`, the securing pass and the chase reads say they are our own re-reads.
    # **4606 -> 4671** (2026-12-04, TASKS R263): the album pass's time left goes to the progress bar as a `TimeLeft` (`time_left` signal, `_left`, `_status_tail`, `_emit_time_left`), set in the same branches of `_album_eta_text` that already decide the figure, so the status line keeps only the words that are not the time.
    # **4671 -> 4699** (2026-12-04, TASKS R263): the securing pass gives the bar its whole pass's time left (`_securing_whole_pass_left`), read from the read that is running.
    # **4699 -> 4706** (2026-12-05, TASKS R216: `RipParameters.extra_output_formats`, so the free-space floor counts the ticked formats)
    # **4706 -> 4716** (TASKS R357 (2026-12-14)): the cancelled rip's log wait covers the rescue's wait (`cancel_rescue.RESCUE_READ_WAIT_S`), its docstring says why, and the module import; the `_exit` note no longer puts the footer in `atexit`.
    # **4716 -> 4730** (2026-12-16, TASKS R44): the securing pass's kept record read per track where it is kept (`_securing_reading`) and its property `securing_pass_reading`, for that pass's own error positions.
    # **4730 -> 4764** (2026-12-16, TASKS R49, the owner's "Same limit on the album pass"): `RipParameters.disc_track_seconds` (the scanned TOC's lengths), `_album_pass_time_limit`, the album pass's `-Z` handed the limit on each pass that reads with `-Z`, and its `[plan]` line; the rule itself is `securing_time_limit.album_pass_time_limit`.
    # **4905 -> 4929** (2026-12-27, TASKS R456): the ladder asks `read_speed_lock` after each pass and keeps the pass before's speeds.
    # **4929 -> 4964** (2026-12-28, TASKS R468): the check handed in, stopped by `cancel()`, and bound to this rip's album (`_repair_check_for`).
    # 4970 -> 4995 (TASKS R448, a track rebuilt from its reads)
    # 5007 -> 5015 (2026-12-29 (TASKS R527): `.43`'s lines)
    # 5015 -> 5018 (R527: the refusal of a file that is another's by a link)
    "workers/rip_worker.py": 5018,  # 2026-12-28 (TASKS R476, R480): +6, no repair is counted on after exit 1, and the slowest speed is handed on.  # 2026-12-26 (TASKS R443): -1, the class docstring names `start_worker_thread`.  # 2026-12-26 (TASKS R436): +38, the output folder is held while cyanrip runs in it, and the log is looked for where it went.  # 2026-12-24 (TASKS R431, the *Disc template* that no rip read is gone): -2.  # 2026-12-24: +22, a refused time left in the securing pass is said once per pass, cyanrip's own opening estimate as a debug line and ours as a warning (`_note_refused_eta`), beside the estimate that refuses it.  # 2026-12-21 (TASKS R403, KDD-53): +12, a cancelled pass records `ripper.cancelled` with its argv, exit code and output, through `rip_failure_evidence`.  # 2026-12-19 (TASKS R332): +7, the comment saying why the failure hint takes the screened line, the one the log pane shows; the change itself is three words.  # 2026-12-16 (TASKS R49, Stop this track on cyanrip .39's --stop-track-file): +66, the two signals, the rip's stop file made before the first pass and removed at the end, handed to every pass, the stop lines read off the stream (and graded info, the person's choice), and a stopped track kept out of the securing pass and the chase; the logic is `stop_track.py`'s.  # 2026-12-28 (TASKS R457): +12, `RipParameters.drive_obeys_speed`, and the ladder's lock starts from it.
    # **4134 -> 4140** (2026-10-14, TASKS P1 #1, the disc ripped against the disc looked up): `RipParameters.lookup_disc_id`, the scanned disc ID carried with the rip.
}


def _module_line_counts() -> dict[str, int]:
    """Every module's line count, package-relative."""
    return {
        _rel(path): len(path.read_text(encoding="utf-8").splitlines())
        for path in _source_modules()
    }


# --- §6, second population: the maintainer tooling (2026-10-05) --------------
#
# The convention says "Modules: small and focused", not "modules under
# `src/platterpus`", and the ratchet above read only the package. TASKS'
# `scripts-outside-gates` recorded the gap: `scripts/laplang/lsl3.py` had grown
# to 428 lines with nothing noticing. `scripts/` is where the handshake tooling,
# the generators and the gate runner live, and they are maintained by the same
# people under the same convention, so they are held to the same ratchet.
#
# `build/` is in the population too, for the same reason: `build/make_icon.py` is
# Python we maintain, and the only reason it was outside is that the glob was
# rooted at the package. It is one file under the line today, which costs nothing
# to watch. The population is `conftest.maintained_tooling_modules`, the one
# definition every gate extended past the package reads, so they cannot disagree
# about what "the tooling" is; its comment says why `build/` is not walked
# recursively. `tests/` is deliberately NOT: 139 of its 280 modules are over 300
# lines (measured 2026-10-05), because a test module holds one subject's
# evidence and its length tracks the cases, not the jobs. Whether a test module
# should be split is a different question from whether a product module should,
# and answering it belongs in its own change rather than as 139 entries here.
#
# Keyed by REPO-relative path ("scripts/handshake.py"), unlike the package
# ledger above, so the two populations cannot share a key by accident: a
# `scripts/check.py` and a package `check.py` would otherwise collide.

#: Floor on the tooling population: 51 modules on 2026-10-05 (50 under
#: `scripts/`, 1 under `build/`). A bar well under that catches a broken glob
#: without tripping on ordinary consolidation.
_MIN_TOOLING_MODULES: Final[int] = 40

#: Floor on the part of that population under `scripts/` alone. The combined
#: floor above could be met by `build/` and a handful of scripts if a subpackage
#: moved, so the directory the gap was found in carries its own.
_MIN_SCRIPTS_MODULES: Final[int] = 35

#: RATCHET — every tooling module over the threshold, at its count on 2026-10-05
#: when this population was added. Same rules as `_OVERSIZE_MODULES`: an entry may
#: shrink or leave, never grow, and no new module may join without a commit that
#: says why. These are recorded, not blessed: `scripts/handshake.py` at 4,365
#: lines is larger than every package module but two (`ui/main_window_rip.py`
#: and `uiscript/runner.py`, measured the same day).
_OVERSIZE_TOOLING: Final[dict[str, int]] = {
    "scripts/evidence_names.py": 357,  # 2026-12-28: +6, the four rips of round 48's short test.  # 2026-12-28: +16, the log folder's name since 0.7.143 (TASKS R442) and the problem log (R462).  # 2026-12-26: one table, what each member of a bundle is filed as, and it grows by a line or two with each kind of rip first filed, +30 for the fork's two-state test (TASKS R441). Cohesive.
    # 2026-10-14, HR-2: one manifest, its branch and every check §3-§5 and §8a
    # ask of them (format, rows, branch shape, tags, laps, move). One subject;
    # the subcommands share the git and manifest plumbing. 350 since HR-2.1
    # (2026-10-14): the two tree checks, `move` and `unchanged`, went to
    # `scripts/evidence_trees.py` rather than this number going up.
    # 2026-11-13: one question, whose turn it is, read from both sides' laps and
    # said two ways (the report and the HANDOFF block's first line, the owner's
    # word of that day). The git reads and the decision share the Lap and Turn
    # types; splitting the turn line from the decision it phrases would put one
    # answer in two files.
    # 2026-12-27, TASKS R460: one question, what a lap leaves out of either side's
    # list as it is sent. The git reads and the comparisons share the two row
    # readers and *our last sent lap*; what the lap's own text must say is already
    # apart, in `scripts/lap_standing.py`.
    # **320 -> 386** (2026-12-27, TASKS R463): what the fork closed since our last lap is
    # one more question of the same two lists, and the four questions of our records are
    # asked from here; what they ask is apart, in `scripts/lap_records.py`.
    "scripts/lap_lists.py": 386,
    "scripts/lap_turn.py": 368,  # 2026-12-28 (TASKS R463): +22, the line in the form both sides agreed, with its two clocks, and what a closing lap of ours expects back.  # 2026-12-23, TASKS R416: +42, a closing lap's `none` read as the next round's opener.
    "scripts/evidence_manifest.py": 411,  # R394 withdrawn (2026-12-21): 403 -> 411, `format` accepts a row moved back off the rewrite never swapped in (`_back_on_evidence`, with why) instead of onto it, and `branch` refuses a filing on `evidence-purged`. R394 (2026-12-19): 365 -> 403, the one rewrite of `evidence`: `format` accepts a row moved only through the commit map (`_rewritten_once`, with why), and `branch`/`tags` read both of the branch's names until the owner's swap. HR-2.2 d (2026-12-08): the `defaults` command, run in CI, 359 -> 365. R269 (2026-12-08): HR-2.2 b, correcting_commit filled or replaced, never emptied, 351 -> 359. +1 2026-10-27: encoding="utf-8" beside text=True (follow-up review item 5)
    # 2026-10-14, HR-2 §6-§7: the manifest's parser and the by-hash fetcher a
    # checker reads evidence through. Splitting the fetcher from the parser
    # would leave each needing the other's types.
    # 348 from 333 (2026-11-17): the evidence-branch fetch keeps older
    # commits reachable after the tip is read; that fix is the fetcher's own.
    "scripts/laplang/evidence.py": 438,  # R394 withdrawn (2026-12-21): 411 -> 438, `evidence-purged` is no second name: the commits only it holds, the one sent lap read as their record, and the refusal of any other citation of them, with why, beside the check that decides a citation. R394 (2026-12-19): 380 -> 411, `evidence-purged` read as a second name for `evidence` until the owner swaps the rewritten branch in, with why, in the one module that fetches the branch. R269 (2026-12-08): the six-field manifest shape, read beside the five-field one (HR-2.2 f), 348 -> 380.
    # **632** (2026-10-12): joined at birth, recorded with its reason rather than
    # split. One job, judging one Bash call against Critical rule #8, run by Claude
    # Code as a single script; about half its lines are comments and docstrings for
    # a reader who does not know shell or git internals. Splitting it would make a
    # hook import a sibling module from `.claude/hooks/`. If it grows, the shell
    # reader (`strip_heredoc_bodies` to `_parse_git_words`, about 140 lines) is the
    # part to move first.
    ".claude/hooks/audio_guard.py": 634,  # +2 2026-10-27: encoding="utf-8" beside text=True (follow-up review item 5)
    # **320 -> 326** (2026-10-05): `_REQUIREMENT` rewritten greedy, linear rather
    # than quadratic on a run of spaces, with the five lines saying why it is shaped so.
    # 326 -> 333 (2026-12-28, TASKS R516: PySide6_Essentials is imported as PySide6)
    "scripts/bommap/reading.py": 333,
    "scripts/bommap/render.py": 359,
    "scripts/bommap/ripper_entries.py": 333,  # 340 -> 333 (2026-12-14, TASKS R241): upstream's address is read from `deps/fork_source.py`, not parsed out of the retired colon kit's setup script.
    # **381 -> 387** (2026-12-02): `journalctl`, an optional read-only host tool on the owner's word that day, and `eject`'s second use, the drive-cap test's tray cycle; each tool's note lives in this one table.
    "scripts/bommap/tool_entries.py": 389,  # R254 (2026-12-14): +2, journalctl now also reads each rip's own window for its SATA link check.
    # **472** (2026-10-07, KDD-42 W4): joined at birth, recorded with its reason
    # rather than split to hit the number. One job, a walkthrough run folder in and
    # the guide's images folder out, whose parts have no second caller: the burst
    # check, the two ffmpeg passes, the all-or-nothing move and the report. If it
    # grows, the pure burst check (`_MANIFEST`, `Manifest`, `parse_manifest`,
    # `_frame_problem`, `_check_burst`: about 100 lines) is the part to move first.
    "scripts/build_walkthrough_media.py": 472,
    # **498 -> 499** (2026-10-05): lint and format-check read `scripts/` and `build/`
    # too (KDD-41, C8), from one `ruff_paths` tuple both gates share.
    "scripts/check.py": 540,  # 2026-12-16: +40, a failed tests gate ends with every failing test by name, read from the full output (failing_tests, failing_list): the excerpt had cut four real failures from view. The runner's own concern. +1 2026-10-27: encoding="utf-8" beside text=True (follow-up review item 5)
    # **534 -> 560** (2026-10-17, round 35 lap 6): the maximal argv taken over both builds we may drive, so a flag gated on the build under review is in §3.
    # **560 -> 569** (2026-10-21, round 36 lap 1 S4 to S6): `.26`'s three rows declared fork-only, with the citation that shows upstream prints none of them.
    # **569 -> 575** (2026-10-26, round 36 lap 7 S5): `.27`'s `Kept read began:` declared fork-only, with the citation into their source and their P2.
    # **575 -> 580** (2026-10-26, round 36 lap 7 S6): `.27`'s `not written whole:` declared fork-only, with its citation.
    # **580 -> 585** (2026-10-26, round 36 lap 8 S21): `.27`'s `Pregap search:` declared fork-only, with the citation into their source and their P2.
    # **585 -> 591** (2026-10-26, the fork's round 36 lap 10 S11, TASKS R81): the proposed `Re-read limit:` header declared fork-only, with its citation.
    # **591 -> 600** (2026-11-04, the fork's round 38 lap 1, `.29` proposed): the three proposed fork-only rules, with why the cover-art header is not one.
    # **600 -> 606** (2026-11-05, the fork's `.30`, round 38 lap 8 S16 and S17, our lap 9 S10): `track_other_read` declared fork-only, with its source citation.
    # 606 -> 609 (2026-11-11, round 39): the maximal argv asks for `--reread-time-limit`, which the securing pass now sends to a build that lists it, so §3 says so.
    # **609 -> 614** (2026-11-11, round 39, `.31`): `secure_rerip_accuraterip_matched` declared fork-only, with its source line and P2 row.
    # **614 -> 616** (2026-11-11, round 39, `.31`): the maximal argv asks for `--reread-until-accuraterip 2`, so the consumer contract publishes the flag for the build that lists it.
    # **616 -> 620** (2026-12-03, TASKS R220): `encoder` declared fork-only, with its source line; upstream's `master` prints no `Encoder:` row.
    # **-> 624** (2026-12-03): the round 44 branches' changes to this module, merged.
    # **624 -> 640** (2026-12-03, round 44): section 3 gains the offset search (`-f`, from `offset_search_args`; it was missing), `.37`'s two app-rip sends in the maximal argv, and the drive scripts' `--read-c2`, each from its own gate.
    # 722 -> 726 (2026-12-29, TASKS R525: two of `.42`'s lines declared the fork's)
    "scripts/emit_dependency_contract.py": 727,  # 2026-12-29 (TASKS R527): +1, `.43`'s `track_filled_in` marked fork-only.  # 2026-12-28 (TASKS R457): +13, the flags of drive setup's speed check, from the function that builds them.  # 2026-12-28 (TASKS R515): +6, `.42`'s two rows of its last step marked fork-only.  # 2026-12-28 (TASKS R475): +4, `.42`'s `speed_at_exit` marked fork-only.  # 2026-12-27 (TASKS R454): +18, thirteen more rules declared fork-only and two taken off, now that upstream's own strings are read, with why.  # 2026-12-27 (TASKS R452, the fork's `.41`): +5, `media_no_disc` declared fork-only, with why.  # 2026-12-26 (TASKS R439): +5, `media_query_failed` declared fork-only, with why.  # 2026-12-23: +8, `.40`'s three rules declared fork-only with where its source prints them (the fork's round 47 lap 1 S5 and S7).  # 2026-12-16 (TASKS R49, Stop this track on cyanrip .39's --stop-track-file): +3, the stop file in the maximal argv, so section 3 lists the flag every app rip sends to a build that takes it.  # 2026-12-16: +6, `track_not_read_whole` declared fork-only with its source line (R372).  # 2026-12-16: +5, `read_libraries` declared fork-only with its source line (R372).  # +4 2026-12-03: the declarations probe's flags join section 3 (R152); +5 2026-12-09: `track_pregap_reread` joins the fork-only rules (round 45 lap 9 S9); +4 2026-12-09: `accurate_stream_measured` joins the fork-only rules (round 45 lap 9 S10)
    # **849 -> 908** (2026-10-06): the emitter stops writing into the repository.
    # `OUT`, a path into `docs/handshake/outbound/`, became `OUT_NAME` plus a
    # required `--out DIR` that `refusal_for_destination` refuses inside the
    # working tree, and `--check` verifies in memory instead of diffing a committed
    # copy. Kept here because the guard is the emitter's own output contract.
    # **908 -> 938** (2026-10-11, protocol v8 E10): `_strip_fences` loads
    # `round_digest.py` and asks its fence rule, replacing a regex of its own; the
    # growth is the loader and its reason, the price of one rule for every reader.
    # **938 -> 945** (2026-10-12): `PARTS` moves to our round 32 lap 2, with the
    # dated "why it moved" note every move of it has carried.
    # **945 -> 952** (2026-10-14): `PARTS` moves to our round 33 lap 2, the same way.
    "scripts/emit_envelope.py": 993,  # 2026-12-21: +1, the envelope leads with round 46 lap 10, released.  # 2026-12-21: +1, the envelope leads with round 46 lap 8, released.  # 2026-12-17: +1, the envelope leads with round 46 lap 6, released.  # 2026-12-16: +1, the envelope leads with round 46 lap 4, released.  # 2026-12-16: the envelope leads with round 46 lap 2, with the line saying why, as each earlier lap has.  # R45 lap 12 (2026-12-14): the envelope leads with lap 12, with why it moved, 982 -> 988. R45 lap 10 (2026-12-10): the envelope leads with lap 10, with why it moved, 976 -> 982. R45 lap 8 (2026-12-09): the envelope leads with lap 8, with why it moved, 971 -> 976. R45 lap 6 (2026-12-08): the envelope leads with lap 6, with why it moved, 965 -> 971. R45 lap 4 (2026-12-08): the envelope leads with lap 4, with why it moved, 959 -> 965. R45 (2026-12-08): the envelope leads with round 45 lap 2, with why it moved, 952 -> 959.
    # **new at 341** (2026-10-26): `scripts/evidence_file.py` stages, verifies, redacts and commits a run's evidence; the round 36 runs added the verified-read chase's record, filed by verifying each embedded log. One job, the filing.
    # **341 -> 370** (2026-11-17, R186): `filing_hosts` and `--skip-host`, so a filing can leave the filing machine's own name alone when it is also a word the app writes (`vm`, the drive-profile prefix); one small function beside the stage step it feeds.
    "scripts/evidence_file.py": 453,  # 2026-12-21: both changes of that day, 453 lines: R407 masks drive serials in `stage`, and R394's withdrawal has `commit` refuse a parent only `evidence-purged` holds. # R407 (2026-12-21): 429 -> 456, a drive's serial masked in every filed member: every serial any member declares is found first, so a member that names one without a reply of its own is masked too; a `serials` column, and a signed log's row says so when its serial is masked after the check. R394 (2026-12-19): 411 -> 429, `commit` refuses a parent the evidence rewrite replaced, with why, beside the parent it checks. R392 (2026-12-19): 372 -> 411, a signed log that names a home, host or name is redacted after its check and its row says so, in one place for both a log and a chase record's embedded logs. HR-2.2 a (2026-12-08): six-field rows, with why, 370 -> 372.  # R394 withdrawn (2026-12-21): 429 -> 426, `commit` refuses a parent only `evidence-purged` holds instead of one its map replaced. R394 (2026-12-19): 411 -> 429, `commit` refuses a parent the evidence rewrite replaced, with why, beside the parent it checks. R392 (2026-12-19): 372 -> 411, a signed log that names a home, host or name is redacted after its check and its row says so, in one place for both a log and a chase record's embedded logs. HR-2.2 a (2026-12-08): six-field rows, with why, 370 -> 372.
    "scripts/emit_ripper_inventory.py": 321,  # 2026-12-14 (TASKS R329): `_ROW` rewritten linear (it was cubic on a row of blanks), with why, 316 -> 321.
    "scripts/emit_script_language.py": 506,  # R356 (2026-12-14): +2, the overnight ceiling in the limits table.
    # **4365 -> 4368** (2026-10-05): `_WIRE_FIELD` rewritten greedy (linear in a
    # run of blanks, same matches), one line of it the formatter's wrap.
    # **4368 -> 4453** (2026-10-05): protocol 7. `next_lap_problems` (row C46,
    # `HANDSHAKE-NEXT-LAP` on every lap of a file declaring 7), its two call sites,
    # the bounded value pattern, and `PROTOCOL_VERSION`'s history; one gate row
    # with its reasons, and the module is the gate the row belongs to.
    # **4453 -> 4455** (2026-10-06, the lead-in sweep's finding, TASKS *Found while integrating* item 4): `_SOURCE_NAMED_LAP` reads
    # `round-\d+-` instead of `round-0*\d+-` (same text, linear), and why.
    # **4455 -> 4531** (2026-10-06, TASKS C6): `_fenced_lines`, the one rule for
    # "is this line quoted?", CommonMark's (indented openers, same-character
    # closers at least as long, an unterminated block running to the end), replacing
    # the `_FENCE_BLOCK` regex and `_unfenced_body`'s own toggle. Most of the growth
    # is the docstring: where it departs from CommonMark and in which direction.
    # **4531 -> 4555** (2026-10-06): `_grade_round` prints each close blocker as a
    # `blocks the close:` line (round 30 read `GO`/`GO -> OPEN` with no reason), and
    # `BLOCKS_CLOSE_PREFIX`. The lines report the state `_grade_round` computes, so
    # they belong beside it, not in a module of their own.
    # **4555 -> 4565** (2026-10-07, round 31 lap 2): `DECLARED_PROTOCOL` moves to 7,
    # with the dated reason beside the constant, and the skeleton emits v7's
    # `HANDSHAKE-NEXT-LAP` (row C46), without which it fails its own checker. Both
    # belong where they are: the constant's history and the field list it governs.
    # **4565 -> 4461** (2026-10-11, protocol v8): the CommonMark fence rule moved
    # out to `round_digest.py` (E10, one rule for every reader of a lap), and the
    # release gate's refusal branches and the stable-channel hold went (E9).
    # **4461 -> 4468** (2026-10-11): the announce body scan skips the
    # field's own declaration line, with the incident beside it (our round 31 lap 5).
    # **4468 -> 4544** (2026-10-13, round 32 lap 6): row C29 (`c29_problem`, called
    # from `check_wire_header`) and `protocol_to_declare`, which the emitter now
    # reads so it cannot declare less than the round's record, as our lap 4 did.
    # Both read `_round_files`, `wire_fields` and `_declared_lap`, and sit beside
    # the other wire-header rows they join.
    # **4544 -> 4548** (2026-10-14, HR-2 order C): `PROTOCOL_VERSION` moves to 9,
    # with its dated reason beside the constant, as 6, 7 and 8 were.
    # **4548 -> 4552** (2026-10-15): `DECLARED_PROTOCOL` moves to 9, the same way.
    # **4552 -> 4559** (2026-10-21): the opener floor accepts an LSL `TERM set` as the close condition (the fork's round 36 lap 1), with its pattern as a module literal the regex sweep can time, and `CURRENT_ROUND` 36.
    # **4559 -> 4564** (2026-10-21): `_QUOTATION_OR_CODE` bounded at 4000 characters a span, with five lines saying why (the regex timing sweep measured the unbounded form growing faster than its input).
    # **4564 -> 4568** (2026-10-21): K1's refusal narrowed to the same lap number, as the protocol says, with four lines of why.
    # **4568 -> 4583** (2026-10-21, the fork's round 36 lap 5 S15): the close-by report compares every later lap, either side's, with the first declaration.
    # **4583 -> 4586** (2026-10-27, external review item 3.4): `--announce` dates a release in UTC, not the local day (ruff DTZ011).
    # **4586 -> 4587** (2026-10-27): encoding="utf-8" beside text=True (follow-up review item 5).
    # **4587 -> 4602** (2026-11-16, TASKS R171): `check_outbound_paths` calls `next_round_opener_problems`, a 13-line bridge that hands every declaration to `scripts/next_round_opener.py`, where the §1a rule and its narrowing live, rather than this number taking the whole check.
    # **4602 -> 4623** (2026-11-23, protocol v10 §18): the gate implements 10 (`PROTOCOL_VERSION`) while our laps still declare 9 (`DECLARED_PROTOCOL`), each with the condition that moved it or holds it; the step is the constant, v10 adding no field and no row.
    # **4623 -> 4632** (2026-11-30): the gate implements protocol 11, with the record beside the constant of why it may (v11 byte-identical in both trees, §19), as each version step has carried.
    # **4632 -> 4635** (2026-12-02, round 44): our laps declare 11 (`DECLARED_PROTOCOL`), with the record beside the constant of why they may (our lap 2 S3, their lap 3 S7), as each declared step has carried.
    "scripts/handshake.py": 5600,  # 2026-12-29 (protocol 15, TASKS R463): +9, the step to 15 and a refusal both readings find said once; +34, row C54, a closing lap that names no lap it answers closes nothing, asked beside the two steps of section 5b that read each side's source.  # 2026-12-27 (TASKS R463): +10, `--emit` writes a lap in the form both sides share, its header's order and its sections read from the shared text.  # 2026-12-27 (TASKS R463): +46, `--word`, the owner's words that send a lap, and the fork's own reader asked before it is sent; the rules are `lap_sections.py`'s and `peer_reader.py`'s, and here are their calls.  # 2026-12-27 (TASKS R455): +5, --announce refuses a lap that does not end in exactly one line end.  # 2026-12-27 (TASKS R453, protocol 14; R454, its usage lines): +48, C29 asked where a round closes and not only by `--check`, C28's missing reason named there, and why the gate moved to 14 while our laps declare 13.  # 2026-12-26, TASKS R449: +28, a lap of ours names every open item of both lists; the rule is `lap_standing.py`'s, and here are its two calls, the skeleton's, and `--peer`.  # 2026-12-24, TASKS R158: +293, ten rules of the shared section 8 table this gate never read (C21, C22, C25 to C28, C30 to C33), read by the one check and the one close test that decide a lap and a round.  # 2026-12-23, TASKS R422: +37, a round no longer closes on two `GO`s that name two builds; the rule reads `wire_fields` and joins the close blockers `_grade_round` decides on, so it sits beside them.  # 2026-12-23, TASKS R412: +29, `--announce` refuses a `GO` whose header names another build than the one it approves, asked in the same list as the LSL, version and ledger gates.  # 2026-12-19, TASKS R327: +4, `--announce` refuses a `GO` lap without the §5e ledger, beside the LSL and version gates it already asks there.  # 2026-12-17, TASKS R387: +44, a lap's shared-file versions read from the sentence of the protocol it declares, as the fork's gate reads it, with the earlier laps that rule refuses named as records, in place of the files' own numbers read in the tree a lap was written in (`shared_file_versions` and `_written_in`, removed); beside `--check`, `--announce` and `--emit`, which use it.  # 2026-12-16 (round 46 lap 4): +4, DECLARED_PROTOCOL 13 with its dated note, as the fork's lap 3 S16 declares it.  # 2026-12-16, TASKS R381: +71, our LSL checker run on a lap of ours from round 46 lap 4 by `--check` and `--announce`, with the records it refuses named, and `--emit`'s skeleton rewritten as LSL the checker passes in place of the prose and table it wrote.  # 2026-12-16, TASKS R382: +190, the shared-file versions a lap declares, read against the files in the tree it was written in, beside `--check` and `--announce` that hold a lap to them and `--emit` that writes them; the gate's other wire checks live here.  # 2026-12-16: +9, why the gate implements protocol 13 (v13 §21: two names, no rule; the precondition checked), beside the note for each earlier step.  # R45 lap 4 (2026-12-08): DECLARED_PROTOCOL 12, with why, 4736 -> 4740. protocol 12 (2026-12-08): §5b step 5, rows C50 and C51, belongs beside steps 1 to 4, 4635 -> 4736.
    # 428 lines when TASKS recorded the gap, 433 by the time the ratchet reached it.
    # **433 -> 455** (2026-10-14, HR-2 §6d): B1 places the evidence a statement
    # cites at its own path in the re-run tree, before running the command.
    # Preparing a re-run's tree is this module's job.
    "scripts/laplang/lsl3.py": 455,
    # **324 -> 312** (2026-10-06): git calls and decoding a cited file moved to
    # `scripts/laplang/gitio.py` when the decoder learned UTF-16.
    # **312 -> 331** (2026-10-12, the history rewrite): `Trees._current` looks an
    # old commit ID up in the commit map before git is asked, at the two places
    # an ID is resolved. Resolving a reference is this module's job.
    # **331 -> 398** (2026-10-14, HR-2 §6): `Trees._evidence` decides whether a
    # citation is an evidence citation and resolves it through the manifest; the
    # fetching itself lives in `laplang/evidence.py`. Resolving a reference is
    # this module's job, and evidence is a second ref of record for it.
    "scripts/laplang/refs.py": 438,  # +8 2026-12-21 (TASKS R394 withdrawn): the lap read as the withdrawn branch's record, passed to the evidence check, and its `offrecord` answer kept.  # +23 2026-12-16 (TASKS R381): `Trees._is_ancestor`, each ancestry question asked of git once per check, beside the two resolvers that ask it; a sweep of our 81 LSL laps went from 94 s to 32 s.  # +9 2026-11-13: an evidence citation by a short commit is refused where evidence resolves (TASKS R148)
    "scripts/laplang/rerun.py": 361,
    # **345 -> 348** (2026-10-12, the history rewrite): a re-run of a command at
    # an old commit ID runs at the commit the map says replaced it.
    # **348 -> 372** (2026-10-14, HR-2 §6d): `Scratch.overlay` places a cited
    # evidence file in a scratch tree, refusing to overwrite different bytes.
    "scripts/laplang/scratch.py": 373,  # +1 2026-10-27: encoding="utf-8" beside text=True (follow-up review item 5)
    "scripts/mutation_sweep.py": 502,
    "scripts/probe_argv_surface.py": 423,
    # 2026-12-28 (TASKS R473): joined at 362. One job, setting the run estimate against
    # the filed runs; the step times are read from the same reports the section times are.
    "scripts/refresh_run_estimate.py": 362,
    "scripts/revert_probe.py": 547,  # +1 2026-10-27: encoding="utf-8" beside text=True (follow-up review item 5)
    # **544 -> 618** (2026-10-11, protocol v8 E10): `fenced_lines`, the CommonMark
    # fence rule, moved here from `handshake.py` (which shrank by more) so the gate,
    # this digest and the lap-language checker share one function. It lives here
    # because this file depends on nothing and the gate already loads it.
    "scripts/round_digest.py": 676,  # 2026-12-24, TASKS R158: +15, `check_laps`, the same check over the files a caller holds, for the gate.  # R394 (2026-12-19): 620 -> 661, `redactions`, the reader of the home-folder redaction's ledger, and a row digested by its hash before the edit, so every declared digest still reproduces; the digest is the one place that needs it at row level. 2026-12-14 (TASKS R329): `_LAP_NAME` rewritten linear in a run of zeros, with why, 618 -> 620.
    "scripts/verify_log_surface.py": 362,
}


def _tooling_line_counts() -> dict[str, int]:
    """Every tooling module's line count, repo-relative."""
    return {
        path.relative_to(REPO_ROOT).as_posix(): len(
            path.read_text(encoding="utf-8").splitlines()
        )
        for path in maintained_tooling_modules(REPO_ROOT)
    }


class _SizePopulation(NamedTuple):
    """One population the size ratchet walks, with the ledger that records it."""

    #: What the failure messages call it.
    label: str
    #: Prepended to a key to make it repo-relative (the package ledger is keyed
    #: package-relative, the tooling one repo-relative already).
    repo_prefix: str
    #: Every module's line count, keyed as the ledger is.
    counts: dict[str, int]
    #: The ratchet for this population.
    ledger: dict[str, int]
    #: The ledger's name, so a message says which dict to edit.
    ledger_name: str


def _size_populations() -> list[_SizePopulation]:
    """Both populations, each with its floor asserted before anything reads it.

    The floors are asserted here, once, so no test can read a population that has
    not been shown to be non-empty — the shape that let the package-only sweep
    report on the package while saying nothing about `scripts/`.
    """
    package = _module_line_counts()
    assert len(package) >= _MIN_SOURCE_MODULES, (
        f"only {len(package)} package modules measured (floor "
        f"{_MIN_SOURCE_MODULES}) — the population is broken and this ratchet is "
        "measuring nothing"
    )
    tooling = _tooling_line_counts()
    assert len(tooling) >= _MIN_TOOLING_MODULES, (
        f"only {len(tooling)} tooling modules measured (floor "
        f"{_MIN_TOOLING_MODULES}) — the scripts/ and build/ population is broken"
    )
    scripts = sum(1 for name in tooling if name.startswith("scripts/"))
    assert scripts >= _MIN_SCRIPTS_MODULES, (
        f"only {scripts} modules under scripts/ (floor {_MIN_SCRIPTS_MODULES}) — "
        "the ratchet has stopped seeing the directory it was extended to"
    )
    return [
        _SizePopulation(
            "src/platterpus",
            "src/platterpus/",
            package,
            _OVERSIZE_MODULES,
            "_OVERSIZE_MODULES",
        ),
        _SizePopulation(
            "scripts/ and build/",
            "",
            tooling,
            _OVERSIZE_TOOLING,
            "_OVERSIZE_TOOLING",
        ),
    ]


def test_no_new_module_crosses_the_size_threshold() -> None:
    """A file crossing ~300 lines is a prompt to ask whether it does one job."""
    newly_over = sorted(
        f"{name} ({count} lines) -> {pop.ledger_name}"
        for pop in _size_populations()
        for name, count in pop.counts.items()
        if count > _MODULE_LINE_THRESHOLD and name not in pop.ledger
    )
    assert not newly_over, (
        "CLAUDE.md: 'Split when a file exceeds ~300 lines. One responsibility "
        "per module.' These have just crossed it:\n  "
        + "\n  ".join(newly_over)
        + "\nThe count is a heuristic for cohesion, not a cap — so the question "
        "is whether the module is doing more than one job, and the answer may "
        "legitimately be no. If it is genuinely cohesive, add it to the ledger "
        "named after the arrow with its count in a commit that says why."
    )


def test_no_oversize_module_grows() -> None:
    """The direction the heuristic is actually about.

    A 4,140-line module will not be fixed by a test. It can be stopped from
    becoming 4,300 — which is the difference between a known debt and a
    spreading one.
    """
    grown = sorted(
        f"{name}: {pop.counts[name]} lines, was {recorded} "
        f"(+{pop.counts[name] - recorded})"
        for pop in _size_populations()
        for name, recorded in pop.ledger.items()
        if name in pop.counts and pop.counts[name] > recorded
    )
    assert not grown, (
        "these modules are already past the ~300-line cohesion heuristic and "
        "have grown:\n  "
        + "\n  ".join(grown)
        + "\nMove the new code into a focused module. If the growth genuinely "
        "belongs here, raise the recorded number in a commit that says why — "
        "deliberately, not silently."
    )


def test_the_oversize_ratchet_is_not_stale() -> None:
    """The other direction: the record cannot outlive its subject.

    A stale entry makes the ratchet describe a tree that has moved on, and — the
    part that bites — an entry for a deleted file silently leaves the population
    of the growth check instead of failing it. That is the exact mechanism
    `CLAUDE.md` records for the doc-index check that filtered its own candidates
    to files that still exist.
    """
    for label, _prefix, counts, ledger, ledger_name in _size_populations():
        assert ledger, f"{ledger_name} ({label}) is empty, so it cannot fail"
        gone = sorted(name for name in ledger if name not in counts)
        assert not gone, (
            f"these {ledger_name} entries name modules that no longer exist: "
            f"{gone}. Remove them — an entry with no subject is a check that "
            "quietly stopped."
        )
        shrunk = sorted(
            f"{name}: now {counts[name]}, recorded {recorded}"
            for name, recorded in ledger.items()
            if name in counts and counts[name] <= _MODULE_LINE_THRESHOLD
        )
        assert not shrunk, (
            f"these modules are no longer oversize — delete their {ledger_name} "
            f"entries so they cannot silently grow back:\n  {chr(10).join(shrunk)}"
        )


def test_the_size_ratchet_can_fail() -> None:
    """Non-triviality twin for §6, asserted for EACH population.

    The two ways this could be decoration: the threshold could be so high that
    nothing reaches it, or the recorded counts could be padded so far above
    reality that no realistic growth trips them. Both are asserted against —
    the recorded numbers must be the REAL ones, not headroom. Per population,
    because a second population is the place a padded ledger hides: the package
    entries being exact says nothing about the tooling ones.
    """
    for label, _prefix, counts, ledger, ledger_name in _size_populations():
        over = {n: c for n, c in counts.items() if c > _MODULE_LINE_THRESHOLD}
        assert over, (
            f"no module in {label} exceeds the threshold, so "
            "`test_no_oversize_module_grows` has an empty population there — "
            "either the threshold or the measurement is wrong"
        )
        padded = sorted(
            f"{name}: recorded {recorded}, actually {counts[name]}"
            for name, recorded in ledger.items()
            if name in counts and recorded > counts[name]
        )
        assert not padded, (
            f"these {ledger_name} counts are ABOVE the file's real length, so the "
            "module has that much room to grow before the ratchet notices. Record "
            f"the real count:\n  {chr(10).join(padded)}"
        )


def test_the_size_ratchet_measures_every_committed_module_outside_tests() -> None:
    """The population is closed: nothing we commit outside `tests/` goes unmeasured.

    The ratchet read `src/platterpus` for five weeks while `scripts/` grew a
    428-line module beside it, and nothing could notice, because a sweep only
    reports on what its glob returns. So the population is checked against a
    witness that does not share the glob: git's own list of committed `.py`
    files. A new top-level directory of Python, or a tooling root dropped from
    `conftest.TOOLING_GLOBS`, fails here by name rather than leaving the ratchet
    green over a population that quietly stopped including it.
    """
    listing = subprocess.run(  # fixed argv, no shell
        ["git", "-C", str(REPO_ROOT), "ls-files", "-z", "--", "*.py"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert listing.returncode == 0, (
        f"`git ls-files` failed (exit {listing.returncode}): {listing.stderr!r}"
    )
    committed = {
        name
        for name in listing.stdout.split("\0")
        if name and not name.startswith("tests/")
    }
    # Floor: an empty listing would make the comparison below vacuously true.
    assert len(committed) >= _MIN_SOURCE_MODULES + _MIN_TOOLING_MODULES, (
        f"git listed only {len(committed)} committed modules outside tests/ — the "
        "witness is broken, so it cannot vouch for the population"
    )
    # Read from `_size_populations()`, the function every ratchet test reads, so
    # a population that is measured but not handed to the ratchet counts as
    # unmeasured here too.
    measured = {
        pop.repo_prefix + name for pop in _size_populations() for name in pop.counts
    }
    unmeasured = sorted(committed - measured)
    assert not unmeasured, (
        "these committed modules are in no size population, so no ratchet can "
        "see them grow:\n  " + "\n  ".join(unmeasured) + "\nAdd their directory "
        "to TOOLING_GLOBS in tests/conftest.py (which also puts it under every "
        "gate that reads it), or say here why it is out."
    )


# ==========================================================================
# §7 — `QDesktopServices.openUrl`'s bool is never thrown away
# ==========================================================================
#
# **Found by the lesson-to-gate audit, 2026-08-28, and it was live in a shipped
# build.** `openUrl` returns False when nothing on the system claims the URL —
# no browser handler, no association, a portal that declined — and that bool is
# the only warning there is. Throw it away and the button becomes a coin flip:
# it works on one machine and does nothing at all on another, with no error, no
# log line and nothing to report.
#
# `ui/external_open.py` exists to fix exactly that, and its own docstring cites
# §5.o — *enforce a rule across the codebase, not at the place it was learned*.
# It was applied at three call sites. A **fourth** was then written without it,
# in `ui/main_window_update.py`: *"Open the download page?"* → **Yes** called
# `QDesktopServices.openUrl` directly and discarded the result, so the one
# button offering a user their update silently did nothing on a desktop with no
# browser handler.
#
# That is §5.o landing on the module written to answer §5.o, which is the whole
# argument for this sweep over another careful fix: the rule was known, written
# down, and cited — and still only bound the sites somebody remembered.


def _discarded_open_url_calls() -> list[str]:
    """Every `QDesktopServices.openUrl(...)` whose return value is dropped.

    A call is "discarded" when it is a bare expression statement — `ast.Expr` —
    rather than something whose value is used: assigned, returned, tested in an
    `if`, or passed on. That is the precise shape of the defect, and it is why
    this is an AST walk and not a grep: `if QDesktopServices.openUrl(u):` and
    `ok = QDesktopServices.openUrl(u)` are both correct and a text search cannot
    tell them from the broken form.
    """
    offenders: list[str] = []
    for path in _source_modules():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Expr) or not isinstance(node.value, ast.Call):
                continue
            func = node.value.func
            if isinstance(func, ast.Attribute) and func.attr == "openUrl":
                offenders.append(f"{_rel(path)}:{node.lineno}")
    return offenders


def _open_url_mentions() -> int:
    """How many modules reference `openUrl` at all — the sweep's floor."""
    return sum(
        1 for path in _source_modules() if "openUrl" in path.read_text(encoding="utf-8")
    )


def test_no_module_throws_away_open_urls_return_value() -> None:
    """The regression test for the update dialog's dead button."""
    mentions = _open_url_mentions()
    # Floor: if `openUrl` vanished from the tree entirely (renamed, wrapped,
    # moved to a helper this walk does not follow) the sweep would pass by
    # matching nothing, which is the shape the rest of this file refuses.
    assert mentions >= 1, (
        "no module mentions `openUrl` any more — this sweep is measuring "
        "nothing. If the call genuinely moved, repoint it; do not delete it."
    )
    offenders = _discarded_open_url_calls()
    assert not offenders, (
        "these call sites discard `QDesktopServices.openUrl`'s return value, "
        "which is the ONLY signal that nothing on the system claims the URL — "
        "the button then does nothing, silently, with no log line:\n  "
        + "\n  ".join(offenders)
        + "\n\nUse `platterpus.ui.external_open.open_path_externally` (a local "
        "path) or `open_web_url` (a web address). Both check the bool and show "
        "the user something they can copy."
    )


def test_the_open_url_detector_fires_and_does_not_over_fire() -> None:
    """Both directions, against constructed source.

    The over-fire half is the one that keeps this check alive: flagging a
    correctly-checked call would make it a false-failure machine, and those get
    deleted rather than obeyed.
    """
    broken = ast.parse("QDesktopServices.openUrl(QUrl(u))\n")
    assert any(
        isinstance(n, ast.Expr)
        and isinstance(n.value, ast.Call)
        and isinstance(n.value.func, ast.Attribute)
        and n.value.func.attr == "openUrl"
        for n in ast.walk(broken)
    ), "the detector would not catch the exact line that shipped"

    for correct in (
        "if QDesktopServices.openUrl(QUrl(u)):\n    pass\n",
        "ok = QDesktopServices.openUrl(QUrl(u))\n",
        "return QDesktopServices.openUrl(QUrl(u))\n",
    ):
        tree = (
            ast.parse(correct)
            if "return" not in correct
            else ast.parse("def f():\n    " + correct)
        )
        assert not any(
            isinstance(n, ast.Expr)
            and isinstance(n.value, ast.Call)
            and isinstance(n.value.func, ast.Attribute)
            and n.value.func.attr == "openUrl"
            for n in ast.walk(tree)
        ), f"a correctly-checked call is being flagged: {correct!r}"


# ---------------------------------------------------------------------------
# NO COMMIT MAY CARRY AN UNRESOLVED CONFLICT MARKER.
#
# Shipped to `main` on 2026-09-21 in PR #235: two `<<<<<<< HEAD` blocks sat in
# `CHANGELOG.md`, through nine green CI jobs and a squash merge. `lint` never saw
# them because ruff does not read Markdown; the `changelog` gate checks that
# `[Unreleased]` is empty and the tag's section exists, which both were.
#
# **The cause was a truncated command, not a hard problem.** The merge was run as
# `git merge origin/main 2>&1 | tail -6` — and the output of that command IS the
# list of files needing resolution. Two conflicts appeared in the visible tail
# and were fixed; `CHANGELOG.md` was above the cut. The verification that
# followed grepped the two known files rather than the tree, so it confirmed
# exactly the subset already known. `CLAUDE.md`'s *"a silent truncation reads as
# completeness"*, arriving through a pipe rather than through the product.
#
# A marker is unambiguous, costs nothing to detect, and no judgement is involved
# — which is precisely the kind of thing a person should never be the check for.
# ---------------------------------------------------------------------------

#: Text extensions worth scanning. Binary and vendored trees are skipped; the
#: point is the files a human edits and a merge can conflict in.
_CONFLICT_SCAN_SUFFIXES: frozenset[str] = frozenset(
    {".py", ".md", ".txt", ".toml", ".yml", ".yaml", ".json", ".cfg", ".sh", ".tsv"}
)

#: Directories that are not ours to police.
_CONFLICT_SKIP_DIRS: frozenset[str] = frozenset(
    {".git", "__pycache__", ".venv", "node_modules", ".check-logs", ".pytest_cache"}
)


@pytest.mark.tree_walk  # HR-2 §2: sweeps whatever is filed
def test_no_file_carries_an_unresolved_conflict_marker() -> None:
    """A `<<<<<<<` / `>>>>>>>` pair anywhere in the tree fails the build.

    Anchored at column 0 and requiring the trailing space git writes, so prose
    *about* conflict markers — including this test and the comment above it —
    does not trip it. That exemption is the narrow kind: a real marker always
    starts the line and always carries a label after the space.
    """
    root = Path(__file__).resolve().parent.parent
    opener = re.compile(r"^<<<<<<< \S", re.MULTILINE)
    closer = re.compile(r"^>>>>>>> \S", re.MULTILINE)

    offenders: list[str] = []
    examined = 0
    # The shared walker (`conftest.repo_files`), which skips a directory that
    # vanishes mid-walk; a whole-tree `rglob` raised on one (2026-10-17).
    for path in repo_files(root):
        if not path.is_file() or path.suffix not in _CONFLICT_SCAN_SUFFIXES:
            continue
        if any(part in _CONFLICT_SKIP_DIRS for part in path.parts):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        examined += 1
        if opener.search(text) or closer.search(text):
            rel = path.relative_to(root)
            first = next(
                (
                    i
                    for i, line in enumerate(text.splitlines(), 1)
                    if line.startswith(("<<<<<<< ", ">>>>>>> "))
                ),
                0,
            )
            offenders.append(f"{rel}:{first}")

    assert examined >= 300, (
        f"only {examined} file(s) scanned — the sweep has stopped finding the "
        "tree and would pass over anything"
    )
    assert not offenders, (
        "unresolved merge-conflict markers are committed in these files:\n  "
        + "\n  ".join(offenders)
    )


# --- Code conventions that were rules with no gate (2026-09-25) -------------
#
# Each of these is a convention CLAUDE.md states and nothing checked. Measured the
# day they were written, so each floor and allowlist below records a real count.


def _src_trees() -> list[tuple[str, ast.Module]]:
    return [
        (str(path.relative_to(SRC_ROOT)), ast.parse(path.read_text(encoding="utf-8")))
        for path in sorted(SRC_ROOT.rglob("*.py"))
    ]


def test_every_broad_except_says_why() -> None:
    """`except Exception` is sometimes right (a worker must always finish), and
    the codebase marks each one `# noqa: BLE001 — <reason>`. Eleven of 172 had
    the marker and no reason (2026-09-25), which leaves the next reader unable to
    tell a deliberate catch-all from a lazy one."""
    unexplained: list[str] = []
    handlers = 0
    for rel, tree in _src_trees():
        lines = (SRC_ROOT / rel).read_text(encoding="utf-8").splitlines()
        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler) or node.type is None:
                continue
            types = node.type.elts if isinstance(node.type, ast.Tuple) else [node.type]
            if not any(
                isinstance(t, ast.Name) and t.id in ("Exception", "BaseException")
                for t in types
            ):
                continue
            handlers += 1
            marker = re.search(r"noqa: BLE001(.*)$", lines[node.lineno - 1])
            if marker is None or not re.search(r"[A-Za-z]{3,}", marker.group(1)):
                unexplained.append(f"{rel}:{node.lineno}")
    assert handlers >= 150, f"only {handlers} broad handler(s) found; the scan is blind"
    assert not unexplained, (
        "a broad except must say why it is broad, on its own line "
        "(`# noqa: BLE001 — <reason>`):\n  " + "\n  ".join(unexplained)
    )


#: Modules allowed to `print`, each with the reason. Everything else logs.
#: **A ratchet: it may shrink, never grow.**
_PRINT_ALLOWED: Final[dict[str, str]] = {
    "app.py": "the command-line flags (--version, --doctor, --rig-check…) write to the terminal",
    "cli_compare.py": "the --compare command writes its table to the terminal",
    "rip_audit.py": "the --audit command writes its report to the terminal",
    "deps/uninstall_cli.py": "uninstall.sh's plan and report are written to the terminal",
}


def test_print_is_used_only_by_command_line_output() -> None:
    """ "Log with the logging module, not print" (Code conventions). A print in a
    GUI path goes nowhere a bug report can see."""
    printing: dict[str, int] = {}
    for rel, tree in _src_trees():
        count = sum(
            1
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "print"
        )
        if count:
            printing[rel] = count
    assert sum(printing.values()) >= 20, printing  # floor: 47 measured
    stray = sorted(set(printing) - set(_PRINT_ALLOWED))
    assert not stray, f"print() outside a command-line module (log instead): {stray}"
    stale = sorted(set(_PRINT_ALLOWED) - set(printing))
    assert not stale, f"allowlisted but no longer printing; remove them: {stale}"


#: `setattr` on something other than `self`, each a data write onto an instance
#: whose field name is data. **A ratchet: it may shrink, never grow.**
_SETATTR_ALLOWED: Final[dict[str, str]] = {
    "logging_setup.py": "records the handlers on the root logger so a later call finds them",
    "ui/main_window_rip.py": "writes named fields onto the post-rip record",
    "uiscript/runner.py": "a script's `set` installs a validated Config on the window",
    "user_settings.py": "applies named values to a copy of the Config dataclass",
}


def test_no_clever_metaprogramming() -> None:
    """ "No clever metaprogramming" (Code conventions): no exec/eval, no dynamic
    classes, no metaclasses, no module __getattr__, no computed imports, and
    `setattr` only where a named field is written onto a data instance."""
    forbidden: list[str] = []
    setattr_files: set[str] = set()
    for rel, tree in _src_trees():
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name in (
                "__getattr__",
                "__dir__",
            ):
                forbidden.append(f"{rel}:{node.lineno} module-level {node.name}")
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and any(
                k.arg == "metaclass" for k in node.keywords
            ):
                forbidden.append(f"{rel}:{node.lineno} metaclass")
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            if isinstance(func, ast.Name) and name in ("exec", "eval", "__import__"):
                forbidden.append(f"{rel}:{node.lineno} {name}()")
            if isinstance(func, ast.Name) and name == "type" and len(node.args) == 3:
                forbidden.append(f"{rel}:{node.lineno} type() building a class")
            if (
                name == "import_module"
                and node.args
                and not isinstance(node.args[0], ast.Constant)
            ):
                forbidden.append(f"{rel}:{node.lineno} computed import")
            if isinstance(func, ast.Name) and name == "setattr":
                target = node.args[0] if node.args else None
                if not (isinstance(target, ast.Name) and target.id == "self"):
                    setattr_files.add(rel)
    assert not forbidden, "metaprogramming the conventions forbid:\n  " + "\n  ".join(
        forbidden
    )
    assert setattr_files, (
        "no setattr found at all; the scan is blind"
    )  # 7 sites measured
    grown = sorted(setattr_files - set(_SETATTR_ALLOWED))
    assert not grown, f"setattr on a non-self object in a new module: {grown}"
    stale = sorted(set(_SETATTR_ALLOWED) - setattr_files)
    assert not stale, f"allowlisted setattr modules that no longer use it: {stale}"


def test_the_metaprogramming_gate_fires_on_what_it_forbids() -> None:
    sample = ast.parse(
        "exec('x')\nKlass = type('K', (), {})\nclass M(metaclass=Meta): pass\n"
        "import importlib\nimportlib.import_module(name)\n"
    )
    names = [
        n.func.id if isinstance(n.func, ast.Name) else n.func.attr
        for n in ast.walk(sample)
        if isinstance(n, ast.Call)
    ]
    assert {"exec", "type", "import_module"} <= set(names)


def test_output_parsers_do_not_split_tool_output_into_columns() -> None:
    """ "Named-group regexes, not column-index splits" (Code conventions), for the
    packages that read external tools: `parsers/` and `adapters/`.

    Scoped deliberately and said so: a whitespace `.split()[N]` there reads a
    COLUMN of a tool's output, which moves when the tool's layout does. A split at
    a named separator (`.split(":", 1)[1]`, `.rsplit("}", 1)[-1]`) is not column
    indexing and is allowed. None existed on 2026-09-25; this keeps it so.
    """
    columns: list[str] = []
    examined = 0
    for rel, tree in _src_trees():
        if not rel.startswith(("parsers/", "adapters/")):
            continue
        examined += 1
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.Subscript)
                and isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Attribute)
                and node.value.func.attr in ("split", "rsplit")
            ):
                continue
            call = node.value
            whitespace = not call.args or (
                isinstance(call.args[0], ast.Constant) and call.args[0].value is None
            )
            if whitespace:
                columns.append(f"{rel}:{node.lineno}: {ast.unparse(node)[:60]}")
    assert examined >= 15, f"only {examined} parser/adapter module(s) examined"
    assert not columns, (
        "a whitespace column split of tool output; use a named-group regex:\n  "
        + "\n  ".join(columns)
    )


def test_the_appimage_is_built_by_python_appimage_only() -> None:
    """Critical rule #2: `python-appimage` is the builder, and `appimage-builder`
    needs the maintainer's sign-off. Nothing asserted which tool the build ran."""
    script = (REPO_ROOT / "build" / "build_appimage.sh").read_text(encoding="utf-8")
    code = [ln for ln in script.splitlines() if not ln.lstrip().startswith("#")]
    assert any("python_appimage build app" in ln for ln in code), (
        "build_appimage.sh no longer invokes python-appimage"
    )
    for workflow in ("release.yml", "appimage.yml"):
        text = (REPO_ROOT / ".github" / "workflows" / workflow).read_text(
            encoding="utf-8"
        )
        assert "bash build/build_appimage.sh" in text, (
            f"{workflow} does not use the recipe"
        )
    users = [
        str(path.relative_to(REPO_ROOT))
        for folder in ("build", ".github", "scripts")
        for path in (REPO_ROOT / folder).rglob("*")
        if path.is_file()
        and path.suffix in {".sh", ".yml", ".yaml", ".py", ".txt", ".toml"}
        and re.search(
            r"appimage[-_]builder", path.read_text(encoding="utf-8", errors="replace")
        )
    ]
    assert not users, f"appimage-builder is used without sign-off: {users}"


#: Modules that run a container tool as a PROGRAM, each with its reason
#: (Critical rule #3: the GUI rips through the host-exported ripper, never by
#: entering the container itself). **A ratchet: it may shrink, never grow.**
_CONTAINER_TOOL_ALLOWED: Final[dict[str, str]] = {
    "drive_control.py": "rule #3's one scoped exception: force-stopping a runaway reader on cancel",
    "deps/fork_source.py": "builds the pinned fork inside the container and exports it (the setup wizard and --install-ripper)",
    "deps/host_setup.py": "creates the `ripping` container during setup",
    "deps/host_teardown.py": "removes what setup created (the container and its image), on uninstall",
    "deps/ripper_wrapper_probe.py": "times `distrobox-enter -- true` to diagnose a wrapper that hangs",
}

#: A string constant that IS a container tool (optionally a path to one), as it
#: would appear as argv[0]. Prose that merely mentions Distrobox does not match.
_CONTAINER_TOOL: Final[re.Pattern[str]] = re.compile(
    r"^(?:\S*/)?(?:distrobox(?:-enter|-export|-create|-rm|-stop)?|podman|docker|toolbox)$"
)

#: The modules on the RIP path. Named so that allowlisting one of them is a
#: separate, visible failure rather than an edit to the dict above.
_RIP_PATH: Final[frozenset[str]] = frozenset(
    {
        "adapters/cyanrip_backend.py",
        "composition.py",
        "rig_check.py",
        "uiscript/runner.py",
        "workers/rip_worker.py",
    }
)


def test_only_setup_and_the_scoped_exception_enter_the_container() -> None:
    """Critical rule #3, which no test enforced (TASKS `rule-3.routing`)."""
    running: set[str] = set()
    for rel, tree in _src_trees():
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and _CONTAINER_TOOL.match(node.value.strip())
            ):
                running.add(rel)
    assert len(running) >= 4, f"only {sorted(running)} found; the scan is blind"
    assert not (set(_CONTAINER_TOOL_ALLOWED) & _RIP_PATH), (
        "a rip-path module was allowlisted to enter the container"
    )
    stray = sorted(running - set(_CONTAINER_TOOL_ALLOWED))
    assert not stray, (
        "these modules run a container tool directly; the rip path goes through "
        f"the host-exported ~/.local/bin/cyanrip (Critical rule #3): {stray}"
    )
    stale = sorted(set(_CONTAINER_TOOL_ALLOWED) - running)
    assert not stale, f"allowlisted but no longer running one; remove them: {stale}"


# ─────────────────────────────────────────────────────────────────────────────
# `assert` in shipped code only narrows a type; it never guards behaviour.
#
# `python -O` deletes every `assert`, so an assert that checks a caller's
# precondition (which thread we are on, whether an argument is in range) is a
# check that disappears under an interpreter flag. The one that did that —
# `run_unknown_post_processing` asserting the GUI thread — is a raise now
# (external review of 2026-10-27, item 3.2). What remains is the shape mypy
# needs: `x is not None` / `isinstance(x, T)`, stating a fact the line above
# already established, whose removal changes no behaviour a correct program
# can reach. Anything else in an `assert` is refused here.
# ─────────────────────────────────────────────────────────────────────────────


def _assert_only_narrows(test: ast.expr) -> bool:
    """True when an assert's condition is purely type narrowing.

    Allowed: ``x is not None``, ``isinstance(x, T)``, and ``and`` of those.
    """
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        return all(_assert_only_narrows(value) for value in test.values)
    if (
        isinstance(test, ast.Compare)
        and len(test.ops) == 1
        and isinstance(test.ops[0], ast.IsNot)
        and isinstance(test.comparators[0], ast.Constant)
        and test.comparators[0].value is None
    ):
        return True
    return (
        isinstance(test, ast.Call)
        and isinstance(test.func, ast.Name)
        and test.func.id == "isinstance"
    )


def test_asserts_in_src_only_narrow_types() -> None:
    """Every `assert` under `src/platterpus` is type narrowing, nothing more."""
    examined = 0
    behavioural: list[str] = []
    for rel, tree in _src_trees():
        for node in ast.walk(tree):
            if isinstance(node, ast.Assert):
                examined += 1
                if not _assert_only_narrows(node.test):
                    behavioural.append(f"{rel}:{node.lineno}: {ast.unparse(node.test)}")
    # Floor: 15 narrowing asserts measured on 2026-10-27. Well under that still
    # catches a scan that walked nothing.
    assert examined >= 8, f"only {examined} assert(s) found; the scan is blind"
    assert not behavioural, (
        "these asserts check behaviour, and `python -O` removes them; raise a "
        "specific exception (or log and refuse) instead:\n  " + "\n  ".join(behavioural)
    )


def test_the_assert_detector_fires_and_does_not_over_fire() -> None:
    """The detector refuses the shape that shipped and allows the narrowing ones."""

    def condition(source: str) -> ast.expr:
        statement = ast.parse(source).body[0]
        assert isinstance(statement, ast.Assert)
        return statement.test

    # The shape that was removed from main_window_rip.py.
    assert not _assert_only_narrows(
        condition("assert threading.current_thread() is threading.main_thread()")
    )
    assert not _assert_only_narrows(condition("assert count > 0"))
    assert not _assert_only_narrows(condition("assert x is not None and x > 0"))
    assert not _assert_only_narrows(condition("assert x is None"))
    assert _assert_only_narrows(condition("assert proc.stdout is not None"))
    assert _assert_only_narrows(condition("assert isinstance(ar, Result)"))
    assert _assert_only_narrows(
        condition("assert a is not None and isinstance(b, int)")
    )


# ─────────────────────────────────────────────────────────────────────────────
# The lint rules that make a `noqa` marker mean something stay selected.
#
# A suppression marker is only a record of a hand-check while the rule it names
# is enabled and `RUF100` would flag it once it stopped suppressing anything.
# Before 2026-10-27 (external review items 3.4 and 3.5) 140 markers named rules
# nothing enabled. These rules are what keeps that from recurring, so dropping
# one from `select` is a decision this test makes visible.
# ─────────────────────────────────────────────────────────────────────────────


def test_ruff_keeps_the_rules_that_give_noqa_markers_meaning() -> None:
    import tomllib

    lint = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
        "tool"
    ]["ruff"]["lint"]
    selected = set(lint["select"])
    for rule in ("S", "DTZ", "BLE001", "RUF100"):
        assert rule in selected, f"ruff no longer selects {rule}"
    # BLE001 markers on handlers that log are required by
    # `test_every_broad_except_says_why`, though ruff would not fire there;
    # `external` is what stops RUF100 from deleting them.
    assert "BLE001" in lint.get("external", []), (
        "BLE001 is not `external`: RUF100 will remove the markers "
        "test_every_broad_except_says_why requires"
    )
    # The security rules are ignored wholesale only where measured and argued.
    assert "S" not in lint.get("ignore", []) and "DTZ" not in lint.get("ignore", [])
