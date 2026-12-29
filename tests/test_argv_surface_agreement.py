"""Every flag we send must be a flag the ripper's published contract lists.

**This is the check that would have caught the ``-V`` blocker without reading a
line of cyanrip's source, and it did not exist.** The fork's ask J10, in their
words: *"you found it by reading genopt.h, and it turned up a blocker on the
first try — which suggests the sweep is worth running across every flag you send,
not only the ones you were changing."*

They are right, and the evidence is worse than that. Round 4's P1 table — a file
committed in this repo, which I said I had verified — lists ``-v`` / ``--version``
and contains **no ``-V`` row at all**. The information that our version probe was
about to break was in the artifact the whole time. I diffed their P2 log lines
against our parser and never diffed their P1 flags against our argv. A
verification that checks one half of a two-half contract is not a verification of
the contract.

So: mechanical, every commit, over the *whole* argv surface.

* **Their half** is P1, derived on their side from the binary's own ``--help``, so
  it cannot drift from what the build accepts.
* **Our half** is the generated consumer contract, derived from a real call to the
  argv builder plus the version-flag tuple, so it cannot drift from what we send.

Two independently generated descriptions of one seam. Where they disagree, the
disagreement is the bug report — the same reasoning both sides adopted for the
log-line half.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from platterpus.cyanrip_cli import VERSION_FLAGS


def _handshake() -> ModuleType:
    """Load `scripts/handshake.py`, which owns the handshake filename convention.

    Loaded rather than re-implemented: the round/lap parser is the *definition* of the
    naming scheme, and a second copy here is a second description of one fact — the
    drift this repository has spent a whole round finding instances of. `scripts/` is
    not a package, hence the spec loader, which is the same shim
    `tests/test_handshake_tooling.py` uses.
    """
    script = Path(__file__).resolve().parents[1] / "scripts" / "handshake.py"
    spec = importlib.util.spec_from_file_location("handshake_naming", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


REPO_ROOT = Path(__file__).resolve().parents[1]
INBOUND = REPO_ROOT / "docs" / "handshake" / "inbound"
CONSUMER_CONTRACT = REPO_ROOT / "docs" / "cyanrip-consumer-contract.md"

#: A P1 row: ``| `-d` | `--device` | Set device path … |``. The long column is
#: optional because older rounds published short flags only.
#:
#: **And the short column is optional, as the word ``none``, from the fork's
#: ``+platterpus.23`` contract on.** Round 32 retired their four short options
#: (``-j -k -u -x``) and upstream rc3 added a long-only ``--acoustid-key``, so the
#: table now carries rows like ``| none | `--diagnostics` | … |``
#: (``cyanrip@aa45b975:PROVIDER-CONTRACT.md:56-59`` and ``:96``). The old pattern
#: required a backticked short flag and matched none of those rows, so the first
#: round to file that contract would have reported ``--consumer`` and
#: ``--diagnostics``, two flags we send on every rip, as absent from a table that
#: lists them. Measured against that file: 44 rows and 83 spellings with the
#: ``none`` arm, and those two flags missing without it.
#:
#: **And a long name may carry a digit, from `.37` on** (2026-12-03): ``--read-c2``
#: (``round-44-lap-05-provider-contract-g01fbb78.md:66``). The long arm was
#: ``--[a-z-]+``, so that row yielded no long flag, silently; it was found when
#: the JSON beside that table, read for the first time, named one flag more than
#: the table did (``test_the_json_and_the_table_beside_it_name_the_same_flags``).
_P1_ROW = re.compile(
    r"^\|\s*(?:`(?P<short>-[A-Za-z])`|none)\s*\|"
    r"(?:\s*`(?P<long>--[a-z][a-z0-9-]*)`\s*\|)?",
    re.M,
)

#: Below this many flags, a document is not publishing a flag table — it is
#: mentioning flags in prose. Their real tables carry 37-39 rows.
_MIN_PUBLISHED_FLAGS = 30

#: The consumer contract's flag inventory line — a sorted space-separated list.
#: The generated contract's flag-inventory line. Short **and long** options: the
#: emitter matched only `-X` until `--consumer` was added, so both the document and
#: this reader silently agreed to ignore a flag we really send. A reader as narrow
#: as the writer cannot detect the writer's narrowness.
_FLAG_TOKEN = r"--?[A-Za-z][\w-]*"
_OUR_FLAGS = re.compile(rf"^({_FLAG_TOKEN}(?: {_FLAG_TOKEN})+)$", re.M)


#: The handshake module, for its round parser and its ordering. **Imported, never
#: re-declared** — and importing the wrong function out of it is what broke this file.
#:
#: It used to bind `_ROUND_NAME`, the module's **grandfathered** `round-6` / `round-6b`
#: regex. That was correct until the 2026-08-04 migration renamed round 7 to
#: `round-07-lap-NN.md`, which `_ROUND_NAME` does not match at all — so **every one of
#: round 7's ten inbound laps became invisible to this test**, and it silently fell back
#: to diffing our argv against **round 6's** flag table. Measured, not inferred: the
#: label read `round-6.md + round-6b.md + round-6c.md` while the fork was on lap 21.
#:
#: That is the fourth place in this repo to grow its own round parser and the fourth to
#: break on the same migration. `round_number` accepts both name forms and `sort_key` is
#: the one ordering; nothing here re-spells either.
_HS = _handshake()

#: The oldest round whose flag table we are willing to check against. **A ratchet: it
#: may rise, never fall.**
#:
#: Falling back to an older table is legitimate — "the contract is unchanged" is a
#: complete answer and round 7 gave it — but *silently* falling back is not, because a
#: stale table is precisely how the ``-V`` blocker survived a round of verification.
_TABLE_ROUND_FLOOR: int = 6

#: How many rounds behind the newest inbound round the table we read may be. **Also a
#: ratchet, and it is currently 1 because that is the measured truth, not the goal.**
#:
#: Measured 2026-08-05: **0.** Round 7 lap 25 shipped `PROVIDER-CONTRACT.md` itself,
#: archived under `inbound/artifacts/`, so this check now reads the round's OWN table —
#: 82 flag spellings over 42 rows — instead of one from before the round opened.
#:
#: It was 1 for the whole of round 7 until then, and the comment it replaces is worth
#: keeping in view: *"none of round 7's twenty-one laps embeds a P1 flag table; every one
#: names ``PROVIDER-CONTRACT.md @ <commit>`` in the fork's repository, which is not
#: present here"*. That was true, and it meant the fork's own `40 → 41` flag change
#: (`-j`, their lap 21 §C3) was structurally invisible to us. **The table arriving is
#: only half of the fix — a contract sitting in a directory nothing reads changes
#: nothing**, which is why the artifact resolution above exists and why this number
#: reaching 0 is the part that proves it did.
#:
#: Recorded as a number rather than left implicit because *a silent truncation reads as
#: completeness*: without this, the check reports agreement about a surface it is
#: reading from before the round opened. Asked for in lap 22 §C.
#: **1 as of 2026-08-17, and the reason is that there is nothing to lag behind.**
#: Round 10 lap 1 §I declares the provider contract *"unchanged since round 9 lap 11 —
#: no flag, no log line, no exit code moved"*, and reports
#: `gen-provider-contract.py --check` exiting 0 at their pin. So round 9's table IS the
#: current argv surface; the lag is nominal rather than a gap in what we can check.
#: **Returns to 0 the moment they publish a round-10 table** — this is a ratchet with a
#: written reason per value, and the value may shrink at any time.
#:
#: **2 as of 2026-08-17, and the reason is a MEASUREMENT rather than a declaration.**
#: Round 11 opened without a flag table. Raising a safety ratchet to make one's own
#: suite go green is the instinct this file exists to resist, so the number moved only
#: after checking the thing the table describes, in the fork's own repository:
#:
#:     git diff b56f936..c455683 -- src/cyanrip_main.c   ->  empty
#:
#: `src/cyanrip_main.c` is where cyanrip parses its argv, and it is **byte-identical**
#: between round 9's pin — whose table this check reads — and round 11's. So round 9's
#: P1 table describes the current binary's flags exactly, and the lag is nominal.
#:
#: **The same measurement says the other half of the seam DID move**, which is why it
#: is recorded here rather than waved through: `src/cyanrip_log.c` changed over that
#: span (+18/-2), adding the ` -- released build` suffix and its parenthesised
#: continuation line. That is round 10's deliverable, and the *output* half is checked
#: elsewhere — `tests/test_cyanrip_log_parser.py` and the continuation folding in
#: `parsers/cyanrip_log.py`. Naming both halves here because checking one half of a
#: two-half contract is the failure that shipped the `-V` blocker.
#:
#: **Back to 0 the same day, on their round-11 lap 3.** They attached
#: `PROVIDER-CONTRACT.md` generated at `c455683` to the lap itself — which cost them
#: a fix to `make-envelope.py` first, because a one-lap-plus-artifacts envelope was
#: the one shape it refused. It is committed at
#: `inbound/artifacts/round-11-lap-03-provider-contract-gc455683.md` and this check
#: now reads the current pin's own table.
#:
#: The excursion 1 → 2 → 0 is left in the history deliberately, as the earlier one
#: was: a recorded gap that closes is the mechanism working, and a number that moves
#: in both directions with a written reason each time is what makes it a ratchet
#: rather than a preference. It was deliberately NOT satisfied by fetching their
#: contract out of their repository — the record is what was *exchanged*, and a
#: document we helped ourselves to is not one they published to us. Their lap 3 §3:
#: *"you were right not to help yourself to the copy in our repository."*
#: **0 -> 1 on 2026-09-12, when round 17 opened without a provider contract.**
#: Their lap 1 ships no `PROVIDER-CONTRACT.md` artifact, and the reason is in its
#: §2, derived rather than asserted: `tools/contract-delta.py` reports *"No section
#: changed"* between `+platterpus.11` and the `fe4d2c4` candidate — no P1 flag, no
#: P2 line, no P4 exit code, no P5 message differs. A pure version bump should look
#: exactly like that. So round 16's table IS the candidate's table in substance, and
#: the lag is one round of *filing*, not one round of drift.
#:
#: **Deliberately not closed by fetching their contract from their repository**, for
#: the reason recorded below and conceded by them in their round-9 lap 3 §3: the
#: record is what was *exchanged*, and a document we helped ourselves to is not one
#: they published to us. It closes when they file one, which the release will bring.
#: **1 -> 2 on 2026-09-13, when round 18 opened.** Round 17 shipped no provider
#: contract (a pure version bump whose `contract-delta.py` reported "No section
#: changed"); round 18 ships none because it is a SPECIFICATION round proposing a
#: testing procedure, whose own `HANDSHAKE-BREAKING` reads *"None, and none is
#: possible from this round… No log line, argv, exit code, schema or output file
#: changes, and the pin does not move."*
#:
#: So round 16's table IS the current binary's table: the pin has not moved since
#: `fe4d2c4` was published and neither intervening round touched the argv surface.
#: The lag is two rounds of FILING, not two of drift.
#:
#: **Second consecutive raise, which is the thing to watch.** A lag that only grows
#: stops being a ratchet. It closes the moment a round ships a contract; if a third
#: passes without one, ask for the table rather than raise this again.
#:
#: **BACK TO 0 on 2026-09-14, hours after the raise below. Round 19 lap 3
#: answered Q2 by SHIPPING the contract** — filed at
#: `docs/handshake/inbound/artifacts/round-19-lap-03-provider-contract-g7b2fda6.md`
#: (sha256/16 `bc7285f65e37a909`, 73,486 bytes, source anchor
#: `2a3d4f2934b39d6a`, all three recomputed here rather than accepted). So the
#: flag table we check against is now the current round's own and there is no
#: lag at all. **The excursion is left in the history deliberately**, as the
#: 2026-08-15 note below says: a recorded gap that closes is the mechanism
#: working, and a number that only ever grows is not a ratchet.
#:
#: **And asking was the right move rather than raising a third time.** The raise
#: was defensible — the argv surface's non-movement was derived from their tree,
#: not inferred from the pin sitting still — but the ask is what produced the
#: artifact, and the artifact settles it permanently. Their contract's diff
#: against the round-16 table is three lines, only one of which is not
#: provenance: a single P5 citation moved `cache_probe.c:232` -> `:261` because
#: that commit added 38 lines of comment. **No P1 flag, no P2 line, no P4 exit
#: code and no P5 message text differs** — confirmed independently by
#: regenerating the fatal-message inventory from the new contract and getting a
#: byte-identical 120 P5 + 7 P5a.
#:
#: *(The superseded raise, kept for the record:)*
#: **2 -> 3 on 2026-09-14, and the instruction above was followed rather than
#: skipped: the ask is in round 19 lap 2 §H Q2.** Round 19 is a procedure round
#: that ships no contract, so this is the third. What makes the raise defensible
#: rather than the drift the note warns about is that the argv surface's
#: non-movement is now **derived from their tree** instead of inferred from the
#: pin sitting still: `git rev-list --count fe4d2c4..0013c56` is 47, exactly one
#: of those commits touches `src/` (`7b2fda6`), and that commit's diff contains
#: zero non-comment lines. A surface cannot move across a span with no executable
#: change in it. That is a stronger statement than "the pin has not moved" and it
#: is the only reason this is a raise and not a request to stop.
#:
#: **If a fourth round passes with no contract, do not raise this again** —
#: re-derive the span as above, and if it is still empty say so in the lap and
#: leave the number where it is until a contract arrives. A derivation that has to
#: be redone every round is a sign the artifact should be shipped.
#:
#: **0 -> 1 on 2026-09-23, round 25.** Round 25 is a TEXT round — PROTOCOL v6,
#: OWNERSHIP v3, seam-rules v6 — and its lap 1 ships no provider contract, so the
#: newest table is round 24's (`round-24-lap-01-provider-contract-g2e6d97d.md`).
#: Derived, not inferred, in a full clone of their tree: `git diff 3e01bb3 39dee09
#: -- src/ meson.build` is **empty** (39dee09 is the commit their lap 1 names as
#: `FROM-COMMIT`), and round 24's contract was built at `2e6d97d`, whose `src/` and
#: `meson.build` equal `3e01bb3`'s. So the argv surface cannot have moved: the lag is
#: one round of filing, not one of drift. Back to 0 when a round ships a contract.
#: **1 -> 0 on 2026-09-23, round 26**: the pin moved to `.15`, and `.15`'s own
#: `PROVIDER-CONTRACT.md` (built at `g37f946b`, committed at `df91ae7`) is filed as
#: round 26's, so the table checked against is the current round's again.
#: **0 -> 1 on 2026-09-24, round 27**: their lap 1 opens on `.16` (`221a1df`) and
#: ships no provider contract, so the newest filed table is round 26's. Derived, in
#: a full clone of their tree: `PROVIDER-CONTRACT.md` at `221a1df` (built at
#: `gf56c16c`) differs from `df91ae7`'s ONLY in source line numbers, the `Build:`
#: line and the source anchor (a diff with every `file.c:NNN` normalised is empty),
#: and `git diff df91ae7 221a1df -- src/` touches no option parsing: the `media`
#: tag in `cyanrip_main.c` and the AccurateRip tally in `cyanrip_log.c`. So the
#: argv surface is round 26's exactly. Back to 0 when a round files a contract.
#: **1 -> 2 on 2026-09-26, round 28**: their lap 1 opens on `.17` (`e0471f4`) and
#: again ships no provider contract. Derived the same way, in a full clone of their
#: tree: `PROVIDER-CONTRACT.md` at `e0471f4` (built at `g74872db`, whose `src/` and
#: `meson.build` equal `e0471f4`'s) differs from `221a1df`'s only in the `Build:`
#: line, the source anchor and one log wording (the one-frame Accurip parenthetical
#: round 27 accepted), with every `file.c:NNN` normalised. `git diff 221a1df e0471f4
#: -- src/` touches `accurip.c`, `cyanrip_log.c` and `cyanrip_main.h`, and no
#: option parsing. So the argv surface is still round 26's exactly. Not filed here
#: under their lap's name, because their lap did not send it; asked for instead.
_MAX_TABLE_LAG: int = 2
#: **1 -> 0 on 2026-09-23, for round 24**: their lap 1 ships `PROVIDER-CONTRACT.md`
#: generated from the build of the pin under review — `g2e6d97d`, whose `src/` and
#: `meson.build` are identical to the pin `3e01bb3`'s (`git diff --stat 2e6d97d
#: 3e01bb3 -- src/ meson.build` is empty) — which discharges their round 23 lap 5
#: §E item 3. Filed as `round-24-lap-01-provider-contract-g2e6d97d.md`. Its P1 flag
#: table is row-identical to the `2cce60d` contract's, so the raise below was, as
#: its two derivations said, a labelling fact rather than a stale-table risk.
#: **0 -> 1 on 2026-09-22, for round 23, and the instruction above was followed
#: rather than skipped: the ask is in round 23 lap 2 §E Q4.** Their lap 1 ships no
#: provider contract -- it is a hardware + protocol round -- so the table we diff
#: against is round 22's.
#:
#: What makes this a defensible raise and not the drift the note warns about is
#: that the argv surface's non-movement is **derived two independent ways**, not
#: inferred from the pin sitting still:
#:
#: 1. **At the source.** `git diff 2cce60d 2f7d9c9 -- src/` (the reviewed pin to
#:    the build that generated round 22's contract) touches `cyanrip_log.c`,
#:    `cyanrip_main.c` and `cyanrip_main.h`, and **not one changed line is an
#:    option, `getopt` string, `optarg` or argv reference** -- the delta is the
#:    `Track %i read successfully!` rename and encode-count reporting, which is
#:    the OUTPUT half of the seam.
#: 2. **At the artifact.** The `## P1 - Inputs: every command line flag` section
#:    is **byte-identical** between round 22's filed contract (banner `g2f7d9c9`)
#:    and the one in their tree today (banner `g23c18d2`, read at
#:    `cyanrip@8037b73`): sha256/16 `dd2aa6401baa2654`, 7,588 bytes, both.
#:
#: So the flag table we hold describes the reviewed pin's argv surface, and the
#: lag is a labelling fact rather than a stale-table risk. **Do not raise this
#: again without redoing both derivations**, and if a contract still has not
#: arrived by round 26, say so in the lap and leave the number where it is.
#: **Back to 0 on 2026-09-16, for round 21** — the cycle the note below predicted,
#: arriving one round later. Their lap 1 ships `PROVIDER-CONTRACT.md` regenerated at
#: `3952c03` (banner `gb2c9527`, sha256/16 `fb8b4b62d9d0f1c9`), filed here as
#: `docs/handshake/inbound/artifacts/round-21-lap-01-provider-contract-gb2c9527.md`,
#: so the table we diff against is the current round's own and there is no lag left
#: to excuse.
#:
#: What the new contract changes was derived before it was filed, not assumed: **1**
#: of 303 two-column format-string rows (the declared `Retry limit:` rename), **0**
#: of 120 P5 fatal message texts, **0** of 7 P5a, and one P5 citation moved
#: (`diagnostics.c:572` → `:618`). So `emit_ripper_inventory.py` rewrites citations
#: and no message text.
#:
#: *(The superseded value, kept for the record:)*
#: **1 on 2026-09-16, for round 20.** Their lap 1 is a procedure round: it ships no
#: `PROVIDER-CONTRACT.md`, declares `HANDSHAKE-BREAKING: none in this lap`, and moves
#: no pin. So the newest contract on disk is round 19 lap 3's `g7b2fda6` and it is
#: still the current description of `fe4d2c4` — the table is one round behind by the
#: fork's own account rather than by our omission. Back to 0 the moment a round ships
#: one, which is the cycle rounds 17 and 18 already went through.
#:
#: **What this number does NOT excuse, and the reason it is a recorded constant
#: instead of a `>=`:** a round that DID ship a contract we failed to file would look
#: identical from here. The guard against that is
#: `test_the_provider_contract_resolver_is_lap_aware` plus the artifact filename
#: convention — not this constant, which only records how far behind we have agreed
#: to be.
#: **Back to 0 on 2026-08-15**, the same day it went to 1. cyanrip's round-9 lap 3
#: sent `PROVIDER-CONTRACT.md` for `b56f936` in its envelope; it is committed at
#: `docs/handshake/inbound/artifacts/round-09-lap-03-provider-contract-g42fe4f2.md`
#: and the argv check now reads the pin's own table. **Two commits, and the filename
#: carries the other one**: their lap 3 §E states the file was *generated by*
#: `42fe4f2` and *describes* `b56f936`, and the artifact convention names the
#: generating commit. The excursion is left in the history
#: deliberately: a recorded gap that closes is the mechanism working, and the
#: number moving in both directions with a reason each time is what makes it a
#: ratchet rather than a preference.


#: Inbound ARTIFACTS the fork ships beside a lap file — their provider contract among
#: them. Named `round-NN-lap-LL-<what>-g<sha>.md`, so the shared round parser resolves
#: them exactly as it resolves a lap.
#:
#: **This directory is why the check is no longer structurally blind.** Every round-7
#: lap named `PROVIDER-CONTRACT.md @ <commit>` in the fork's own repository, which this
#: repo did not hold — so the newest flag table here was round 6b's and the fork's own
#: `40 -> 41` flag change (`-j`) was invisible. Round 7 lap 25 arrived with the contract
#: itself attached; archiving it under this directory is what lets the round's real
#: table be read instead of a table from before the round opened.
#:
#: Reading artifacts is not a weakening of "read the lap": a contract the fork sends as
#: part of a lap IS part of that lap, and `handshake.py --check` already reads a round
#: as a set of files for the same reason.
_ARTIFACTS: Path = INBOUND / "artifacts"

#: An artifact's name begins with the lap it belongs to: `round-07-lap-25-<what>-g<sha>`.
#: Peeled off so the SHARED round parser still decides what a round number is — this
#: regex only says "an artifact is named after its lap", which is the naming convention,
#: and deliberately does NOT re-spell `round-NN-lap-LL`. Re-spelling it is what broke
#: this file once already (see the `_HS` note above).
_ARTIFACT_LAP_PREFIX = re.compile(r"^(?P<lap>round-\d+-lap-\d+)-")


def _artifact_round(path: Path) -> int | None:
    """The round an inbound *artifact* belongs to, via its lap name. None if unnamed."""
    match = _ARTIFACT_LAP_PREFIX.match(path.name)
    if match is None:
        return None
    return _HS.round_number(path.with_name(f"{match.group('lap')}.md"))


def _file_round(path: Path) -> int | None:
    """The round ANY inbound file belongs to — lap file or attached artifact.

    The single resolver. Within minutes of `_artifact_round` existing there were two
    call sites resolving rounds two different ways and a third asserting on the result,
    which is how this file previously ended up checking a stale table: one of them knew
    about the new naming and the others did not.
    """
    return _HS.round_number(path) or _artifact_round(path)


def _lap_path_of(path: Path) -> Path:
    """The path whose name/header decides an inbound file's ``(round, lap)`` order.

    For a lap file that is the file itself. For an **artifact** it is the lap file the
    artifact is named after, because an artifact carries no wire header and its own name
    is not the canonical ``round-NN-lap-LL`` form — so :func:`handshake.sort_key` reads
    every artifact as ``(0, 1, stem)`` and ranks a round-12 contract *below* a round-1
    lap file. Ordering artifacts by their stem happens to come out right today (the pad
    width is fixed at two digits) and that is exactly the kind of accidental correctness
    this repository keeps paying for.

    Resolving through the lap the artifact NAMES keeps the shared parser in charge of
    what a round and a lap are — the same reason :func:`_artifact_round` exists and does
    not re-spell the convention.

    **The synthetic path points at `INBOUND`, not at the artifact's own directory.**
    `_artifact_round` gets away with `path.with_name(...)` because `round_number` reads
    only the name; `sort_key` reads the file's wire *header*, and a path inside
    `artifacts/` does not exist, so the lap silently defaulted to 1 — which ordered
    round 12 lap 3's contract equal to lap 1's. Header-first is kept (the lap file is
    committed in every case we hold); when it is not, `_round_of` still falls back to
    the name and the stem tiebreak still orders the laps.
    """
    match = _ARTIFACT_LAP_PREFIX.match(path.name)
    if match is None:
        return path
    return INBOUND / f"{match.group('lap')}.md"


def newest_provider_contract() -> Path:
    """The newest committed provider contract, by the shared round/lap parser.

    **Public, and imported by `tests/test_provider_contract_agreement.py` rather than
    re-derived there.** That file read a hard-coded `round-4.md` for nine rounds while
    its own docstring claimed it re-derived from whatever landed last — so the two
    halves of one seam were being checked against contracts nine rounds apart. One
    resolver means the argv half and the log-line half cannot disagree about which
    contract is current, which is the whole point of :func:`_file_round` one screen up.

    Never falls back to an older round silently: the caller asserts the lag against
    :data:`_MAX_TABLE_LAG`, the same recorded number the flag table is held to.
    """
    contracts = sorted(
        _ARTIFACTS.glob("round-*-provider-contract-*.md"),
        key=lambda p: _HS.sort_key(_lap_path_of(p)),
    )
    assert contracts, (
        "no provider contract is committed under docs/handshake/inbound/artifacts/ — "
        "there is nothing to check our parser against"
    )
    return contracts[-1]


def _group_by_round() -> dict[int, list[Path]]:
    """Inbound files grouped by round. **The one grouping, so a test can check it.**

    Extracted from :func:`_newest_round_files` because the regression test for the
    2026-08-04 naming migration first grew its *own* copy of this loop — and so passed
    with the broken version restored, since it was measuring itself rather than the
    thing that decides which table gets read. Identify the subject the way production
    identifies it.
    """
    grouped: dict[int, list[Path]] = {}
    # Lap files AND the artifacts shipped beside them. A provider contract the fork
    # attaches to a lap is part of that lap; excluding it is what left this check
    # reading round 6b's table while round 7 was on lap 25 (see :data:`_ARTIFACTS`).
    for path in INBOUND.glob("round-*.md"):
        number = _HS.round_number(path)
        if number is None:
            continue
        grouped.setdefault(number, []).append(path)
    for path in _ARTIFACTS.glob("round-*.md"):
        number = _file_round(path)
        if number is None:
            continue
        grouped.setdefault(number, []).append(path)
    return grouped


def _newest_inbound_round() -> int:
    """The highest round number present in `inbound/`, by the shared round parser.

    Deliberately NOT read through :func:`_group_by_round` — this is the independent
    witness the grouping is checked against, and one function answering both questions
    is a check that can only agree with itself.
    """
    numbers = [
        n for p in INBOUND.glob("round-*.md") if (n := _HS.round_number(p)) is not None
    ]
    assert numbers, "no inbound handshake rounds on disk"
    return max(numbers)


def _newest_round_files() -> list[Path]:
    """Every inbound file belonging to the newest round, oldest first.

    **A round can arrive in several files, and the flag table need not be in all
    of them.** Round 6 came as a return file with the full P1 table, then two
    amendments: one withdrawing the pin, one a short pin-update note that mentions
    `-k` in prose without restating the table. Reading only the newest *file* saw
    the note and concluded the contract listed almost no flags — every rip flag we
    send failed at once, which reads like a catastrophic seam break rather than
    what it was.

    So the round is read as a set, exactly as `handshake.py --check` reads it.
    """
    grouped = _group_by_round()
    assert grouped, "no inbound handshake rounds — nothing to check the argv against"

    # Walk BACK to the newest round that actually publishes a flag table.
    #
    # "The contract is unchanged" is a legitimate and complete answer — round 7
    # gave it, in prose (§9: everything else unchanged from round 6b), and omitted
    # the provider contract entirely. Keying strictly on the newest round then
    # parsed a file with no P1 table, found almost no flags, and failed every rip
    # flag at once: a total-seam-break signature for a round that had simply not
    # restated something that had not moved.
    #
    # Falling back is not a weakening. The table we check against is still the
    # newest one that exists, and `_newest_inbound_label()` names it, so a reader
    # of a failure knows which round's contract was used. What we must never do is
    # silently check against *nothing*, which is what the floor below prevents.
    for number in sorted(grouped, reverse=True):
        files = sorted(grouped[number], key=_HS.sort_key)
        text = "\n\n".join(f.read_text(encoding="utf-8") for f in files)
        if len(_their_flags(text)) >= _MIN_PUBLISHED_FLAGS:
            return files
    # No round has one. That is a real failure, not something to paper over.
    newest = max(grouped)
    return sorted(grouped[newest], key=_HS.sort_key)


def _newest_inbound_text() -> str:
    return "\n\n".join(p.read_text(encoding="utf-8") for p in _newest_round_files())


def _newest_inbound_label() -> str:
    return " + ".join(p.name for p in _newest_round_files())


def _their_flags(text: str) -> set[str]:
    """Every flag spelling the provider contract publishes, short and long."""
    flags: set[str] = set()
    for m in _P1_ROW.finditer(text):
        if m.group("short"):
            flags.add(m.group("short"))
        if m.group("long"):
            flags.add(m.group("long"))
    return flags


# --- `PROVIDER-CONTRACT.json`: the machine-readable P1, from `.37` on -------------
#
# Our round 44 lap 2 S15 and lap 4 S11 promised the fork (their round 44 lap 1 S22,
# lap 3 S15, their US-10) that this check reads `PROVIDER-CONTRACT.json` in place of
# parsing the Markdown table, for every build that ships one. `.37` is the first
# (`cyanrip@a815ed3:PROVIDER-CONTRACT.json`, filed beside its `.md` as
# `round-44-lap-05-provider-contract-g01fbb78.json`). An older build's contract has
# no `.json`, so its Markdown is still read by :data:`_P1_ROW`: a rig on `.35`
# exists, and its table is the only description of what it accepts.
#
# Why read the JSON at all, when the regex works: P1's Markdown is rendered from
# `--help`, and `.37` reworded every help line (their lap 3 S26), dropping
# `(default: false)` from each switch. Nothing broke this time because the regex
# reads only the first two cells, but a table is a layout and a layout moves. The
# JSON carries the same facts as named fields, from the same source.
#
# **The document is external input**, so it is validated at the boundary by a pure
# function that never raises (:func:`provider_contract_json_problems`), and a
# problem fails the check with the fork's own field named, rather than letting a
# malformed entry silently contribute no flag.

#: The one format version this reader understands (their lap 3 S15: ``"contract"``,
#: ``1``). A later format is a problem, not a best effort: its fields may mean
#: something else.
_CONTRACT_JSON_FORMAT: int = 1

#: The fields every option entry carries (their lap 3 S15).
_JSON_OPTION_KEYS: frozenset[str] = frozenset(
    {"long", "short", "takes_value", "type", "range", "default", "path", "help"}
)

#: ``"type"``'s values (their lap 3 S15). ``uint`` is listed there although `.37`
#: declares none, so a later build using it is not a problem.
_JSON_OPTION_TYPES: frozenset[str] = frozenset(
    {"bool", "int", "uint", "float", "string"}
)

#: ``"path"``'s values, from `seam-commands.md` §1, §2 and §1b (their lap 3 S15).
_JSON_OPTION_PATHS: frozenset[str] = frozenset({"rip", "probe", "other"})

#: The types a ``"range"`` may bound.
_JSON_RANGED_TYPES: frozenset[str] = frozenset({"int", "uint", "float"})

#: A long option as the JSON spells it, dashes included (``"--consumer"``).
_JSON_LONG = re.compile(r"--[a-z][a-z0-9-]*")

#: A short option as the JSON spells it: the letter alone (``"d"``), no dash.
_JSON_SHORT = re.compile(r"[A-Za-z]")


def _is_number(value: object) -> bool:
    """True for a JSON number. ``bool`` is an ``int`` in Python, and not a number here."""
    return isinstance(value, int | float) and not isinstance(value, bool)


def _option_problems(where: str, option: object) -> list[str]:
    """Every way one ``options[]`` entry breaks format 1. Never raises."""
    if not isinstance(option, dict):
        return [f"{where} is a {type(option).__name__}, not an object"]
    problems: list[str] = []
    missing = sorted(k for k in _JSON_OPTION_KEYS if k not in option)
    if missing:
        problems.append(f"{where} lacks {', '.join(missing)}")
    long_name = option.get("long")
    short = option.get("short")
    if long_name is not None and not (
        isinstance(long_name, str) and _JSON_LONG.fullmatch(long_name)
    ):
        problems.append(f"{where}.long is {long_name!r}, not --name or null")
    if short is not None and not (
        isinstance(short, str) and _JSON_SHORT.fullmatch(short)
    ):
        problems.append(f"{where}.short is {short!r}, not one letter or null")
    if long_name is None and short is None:
        problems.append(f"{where} names no option: long and short are both null")
    takes_value = option.get("takes_value")
    if not isinstance(takes_value, bool):
        problems.append(f"{where}.takes_value is {takes_value!r}, not true or false")
    kind = option.get("type")
    if not (isinstance(kind, str) and kind in _JSON_OPTION_TYPES):
        problems.append(
            f"{where}.type is {kind!r}, not one of {sorted(_JSON_OPTION_TYPES)}"
        )
    elif isinstance(takes_value, bool) and (kind == "bool") == takes_value:
        # A switch takes no value and everything else takes one: `.37`'s 55
        # entries all hold to it, so an entry that does not is a misread type.
        problems.append(
            f"{where} is type {kind} but takes_value is {str(takes_value).lower()}"
        )
    bounds = option.get("range")
    if bounds is not None:
        if not (
            isinstance(bounds, list)
            and len(bounds) == 2
            and all(_is_number(b) for b in bounds)
        ):
            problems.append(f"{where}.range is {bounds!r}, not [low, high] or null")
        elif not bounds[0] <= bounds[1]:
            # Written as `not <=` so a NaN bound, which `json` accepts, fails too.
            problems.append(f"{where}.range {bounds!r} has low above high")
        elif not (isinstance(kind, str) and kind in _JSON_RANGED_TYPES):
            problems.append(f"{where} has a range but is type {kind!r}")
    default = option.get("default")
    if default is not None and not isinstance(default, str):
        problems.append(f"{where}.default is {default!r}, not a string or null")
    path = option.get("path")
    if not (isinstance(path, str) and path in _JSON_OPTION_PATHS):
        problems.append(
            f"{where}.path is {path!r}, not one of {sorted(_JSON_OPTION_PATHS)}"
        )
    if not isinstance(option.get("help"), str):
        problems.append(f"{where}.help is not a string")
    return problems


def provider_contract_json_problems(data: object) -> list[str]:
    """Every way a parsed ``PROVIDER-CONTRACT.json`` breaks format 1; ``[]`` if none.

    **Pure and never raises**, whatever ``data`` is (held by
    :func:`test_the_json_validator_never_raises`): it is the fork's document, and a
    validator that throws on a bad one reports a crash where it should report the
    field. A spelling two entries both claim is a problem too, since the flag set
    built from it would hide which one the build means.
    """
    if not isinstance(data, dict):
        return [f"the document is a {type(data).__name__}, not an object"]
    problems: list[str] = []
    fmt = data.get("contract")
    if not (_is_number(fmt) and fmt == _CONTRACT_JSON_FORMAT):
        problems.append(
            f"contract is {fmt!r}; this reader understands format {_CONTRACT_JSON_FORMAT}"
        )
    origin = data.get("generated_from")
    if not (
        isinstance(origin, dict)
        and isinstance(origin.get("version"), str)
        and isinstance(origin.get("commit"), str)
    ):
        problems.append("generated_from is not an object with a version and a commit")
    options = data.get("options")
    if not isinstance(options, list) or not options:
        problems.append("options is not a non-empty list")
        return problems
    seen: set[str] = set()
    for index, option in enumerate(options):
        where = f"options[{index}]"
        problems += _option_problems(where, option)
        for spelling in _json_option_spellings(option):
            if spelling in seen:
                problems.append(
                    f"{where} repeats {spelling}, which an earlier entry names"
                )
            seen.add(spelling)
    return problems


def _json_option_spellings(option: object) -> list[str]:
    """The flag spellings one entry names, as typed on a command line. Never raises:
    a malformed field contributes nothing, and the validator reports it."""
    if not isinstance(option, dict):
        return []
    spellings: list[str] = []
    short = option.get("short")
    if isinstance(short, str) and _JSON_SHORT.fullmatch(short):
        spellings.append(f"-{short}")
    long_name = option.get("long")
    if isinstance(long_name, str) and _JSON_LONG.fullmatch(long_name):
        spellings.append(long_name)
    return spellings


def parse_provider_contract_json(text: str) -> tuple[object, list[str]]:
    """``(document, problems)`` from a ``PROVIDER-CONTRACT.json``'s text. Never raises.

    Text that is not JSON is ``(None, [why])``; deep nesting that exhausts the
    decoder's recursion is reported the same way.
    """
    try:
        data: object = json.loads(text)
    except (ValueError, RecursionError) as exc:
        return None, [f"not JSON: {exc}"]
    return data, provider_contract_json_problems(data)


def contract_json_of(path: Path) -> Path | None:
    """The ``.json`` filed beside a provider contract's ``.md``, if the build shipped one."""
    if "provider-contract" not in path.name:
        return None
    sibling = path.with_suffix(".json")
    return sibling if sibling.is_file() else None


def contract_flags(path: Path) -> set[str]:
    """Every flag spelling the file at ``path`` publishes.

    For a provider contract filed with its ``.json`` (`.37` on), read from the JSON,
    validated first: a problem fails here, naming the file and the field. For
    anything else, the Markdown P1 table, as every older build's contract is read.
    """
    sibling = contract_json_of(path)
    if sibling is None:
        return _their_flags(path.read_text(encoding="utf-8"))
    data, problems = parse_provider_contract_json(sibling.read_text(encoding="utf-8"))
    assert not problems, f"{sibling.name} breaks contract format 1: {problems}"
    assert isinstance(data, dict)
    return {s for option in data["options"] for s in _json_option_spellings(option)}


def _newest_inbound_flags() -> set[str]:
    """Every flag the newest round's files publish: the JSON where one is filed."""
    return set().union(*(contract_flags(p) for p in _newest_round_files()))


#: Flags whose absence from the published table is EXPECTED, not a finding.
#:
#: ``VERSION_FLAGS`` is a *fallback tuple*, tried in order until one exits 0, and
#: the whole point of having more than one entry is that no single flag works on
#: every build: upstream moved version reporting from ``-V`` to ``-v`` after 0.9.3,
#: and the fork re-added ``-V``. So "every flag we send must be in their table" is
#: the wrong assertion for these — the right one is
#: :func:`test_at_least_one_version_flag_is_in_their_table` below, which is what
#: actually protects the probe.
#:
#: Nothing else goes in here. `--verify-log` is deliberately NOT exempt: it is a
#: single flag with no fallback, so if their table stops listing it we want to hear
#: about it before a rip does.
_PROBE_FALLBACK_FLAGS: frozenset[str] = frozenset(VERSION_FLAGS)


def _our_flags() -> set[str]:
    """Every flag the generated contract says we send — rips AND probes.

    The contract enumerates the whole argv surface on purpose: *"a dependency's own
    flags are a validated surface, not trivia"*, and a probe invocation is as much a
    thing we send as a rip is.
    """
    text = CONSUMER_CONTRACT.read_text(encoding="utf-8")
    match = _OUR_FLAGS.search(text)
    assert match is not None, (
        "could not find the flag inventory line in the generated consumer "
        "contract — regenerate it with scripts/emit_dependency_contract.py"
    )
    return set(match.group(1).split())


def _our_rip_flags() -> set[str]:
    """The subset that must appear in their table, one for one.

    Excludes only the version-probe fallback tuple, for the reason on
    :data:`_PROBE_FALLBACK_FLAGS`. Kept as a *derived* set rather than a second
    hand-written list so a new flag is covered by default — the safe direction, and
    the opposite of the hand-maintained allowlist that hid 16 of the fork's fatal
    strings in round 5.
    """
    return _our_flags() - _PROBE_FALLBACK_FLAGS


def test_every_rip_flag_we_send_is_in_the_providers_published_contract() -> None:
    """The rip argv, mechanically diffed against P1."""
    their = _newest_inbound_flags()
    ours = _our_rip_flags()

    # Floors. Either side coming back empty would make this pass vacuously, which
    # is exactly how the `-V` gap survived a round of "verification".
    assert len(their) >= _MIN_PUBLISHED_FLAGS, (
        f"only parsed {len(their)} flags from P1 — regex is wrong"
    )
    assert len(ours) >= 10, f"only parsed {len(ours)} flags from our contract"

    unknown = sorted(ours - their)
    assert not unknown, (
        f"we send flag(s) the ripper's own contract does not list: {unknown}. "
        f"Either the contract is stale or the flag is gone — and a flag that is "
        f"gone makes cyanrip exit 1 without ripping. Checked against "
        f"{_newest_inbound_label()}."
    )


def test_every_version_flag_we_probe_with_is_in_the_published_contract() -> None:
    """THE ONE THAT MATTERED, generalised.

    A version probe is not part of the rip argv, so the rip-flag sweep above
    would not have caught ``-V``. It gets its own assertion because the failure
    mode is uniquely bad: a rejected version flag exits non-zero, which every
    probe in this codebase is built to read as *"the tool is not installed"* — so
    the app reports a working ripper missing.

    At least ONE spelling must be listed. Not all of them: the tuple deliberately
    spans builds, and an older build's spelling is expected to be absent from a
    newer contract. What is not acceptable is *none* of them being listed, which
    would mean we cannot ask this binary its version at all.
    """
    their = _newest_inbound_flags()
    assert len(their) >= _MIN_PUBLISHED_FLAGS, (
        f"only parsed {len(their)} flags from P1 — regex is wrong"
    )

    listed = [f for f in VERSION_FLAGS if f in their]
    assert listed, (
        f"none of our version flags {list(VERSION_FLAGS)} appear in "
        f"{_newest_inbound_label()}'s flag table. Every version probe would exit "
        f"non-zero and the app would report cyanrip missing. Flags the contract "
        f"does list: {sorted(their)}"
    )


def test_the_probe_exemption_is_only_the_version_fallback_tuple() -> None:
    """An exemption list that grows is the rule being retired one flag at a time.

    `VERSION_FLAGS` is exempt from the one-for-one check for a real reason (it is a
    fallback tuple; no single entry works on every build). Nothing else has that
    property, and in particular `--verify-log` must NOT drift in here: it is a
    single flag with no fallback, so their table dropping it is a finding we want
    before a rip discovers it.

    This is the counter to the round-5 lesson from the other side — a hand-maintained
    allowlist in their generator hid 16 fatal strings, and the list was consistent
    with itself the whole time.
    """
    from platterpus.cyanrip_cli import VERIFY_LOG_FLAG

    assert _PROBE_FALLBACK_FLAGS == frozenset(VERSION_FLAGS)
    assert VERIFY_LOG_FLAG not in _PROBE_FALLBACK_FLAGS
    assert VERIFY_LOG_FLAG in _our_rip_flags(), (
        "--verify-log is not in the checked set, so their table could drop it "
        "silently and every rip's log verification would report 'not determined'"
    )
    # And the exemption actually removes something, or it is decoration.
    assert _our_flags() - _our_rip_flags(), "the exemption excludes nothing"


def test_the_contract_enumerates_probes_not_only_the_rip() -> None:
    """The generated contract must describe the WHOLE argv surface.

    A renamed flag is indistinguishable from an absent tool — that is how upstream's
    `-V` removal turned a working fork build into "cyanrip is not installed" — so a
    contract that documented only the rip left our two most failure-prone
    invocations undescribed. Both probes are now derived from the same constants the
    code uses, not restated.
    """
    from platterpus.cyanrip_cli import VERIFY_LOG_FLAG

    ours = _our_flags()
    assert VERIFY_LOG_FLAG in ours, (
        "the contract does not mention --verify-log, which we run after every rip"
    )
    assert ours & frozenset(VERSION_FLAGS), (
        "the contract does not mention any version flag, which we run at launch"
    )
    # Rip flags are still there — this is an addition, not a replacement.
    for rip_flag in ("-d", "-N", "-o"):
        assert rip_flag in ours, rip_flag


def test_the_sweep_can_actually_fail() -> None:
    """A detector that cannot fail is decoration.

    Proven against a constructed contract rather than by reasoning: this is the
    exact shape of the round-4 P1 that lacked ``-V``, and the helper must not
    report it as containing one.
    """
    p1_without_V = (
        "| `-h` | `--help` | Print this text |\n"
        "| `-v` | `--version` | Print the version number |\n"
        "| `-d` | `--device` | Set device path |\n"
    )
    parsed = _their_flags(p1_without_V)
    assert parsed == {"-h", "--help", "-v", "--version", "-d", "--device"}
    assert "-V" not in parsed, "the parser is case-insensitive — it would miss this"


def test_a_long_only_row_is_read_as_its_long_flag() -> None:
    """The ``.23`` table's long-only rows, verbatim, must yield their long flag.

    The rows are copied from ``cyanrip@aa45b975:PROVIDER-CONTRACT.md:56-59``,
    ``:67`` and ``:96``, the contract the fork generated for ``0.9.4-rc3+platterpus.23``. A
    ``none`` short column contributes nothing, and the word itself is not read as a
    flag. The last row keeps the old shape honest: a backticked short flag still
    yields both spellings.
    """
    rows = (
        "| none | `--stall-secs` | Seconds a frame read must stall before reporting "
        "liveness (0 disables) (default: 10) |\n"
        "| none | `--cache-probe` | Measure the drive's readback cache before "
        "ripping (costs seconds; with -I to measure without ripping) (default: "
        "false) |\n"
        "| none | `--consumer` | Identify the calling program in the log (recorded "
        "verbatim, not verified) |\n"
        "| none | `--diagnostics` | Write a machine-readable diagnostics record to "
        "this path (JSON) |\n"
        "| none | `--acoustid-key` | AcoustID user API key, to submit fingerprints "
        "of verified rips |\n"
        "| `-X` | `--no-data-tracks` | Skip data tracks instead of ripping them to "
        "raw binaries (default: false) |\n"
    )
    assert _their_flags(rows) == {
        "--stall-secs",
        "--cache-probe",
        "--consumer",
        "--diagnostics",
        "--acoustid-key",
        "-X",
        "--no-data-tracks",
    }
    # `.37`'s row (`round-44-lap-05-provider-contract-g01fbb78.md:66`): a digit in
    # the long name, which the long arm once could not read.
    assert _their_flags(
        "| none | `--read-c2` | Read each sector with its C2 error pointers, into "
        "--diagnostics |\n"
    ) == {"--read-c2"}


@pytest.mark.parametrize("flag", sorted(_our_rip_flags()))
def test_each_rip_flag_individually(flag: str) -> None:
    """Same assertion, one test per flag, so a failure names the flag in its own
    test id rather than burying it in a list."""
    their = _newest_inbound_flags()
    assert flag in their, f"{flag} is not in {_newest_inbound_label()}'s flag table"


def test_a_round_is_read_as_a_set_of_files_not_only_its_newest() -> None:
    """The regression test for reading one file when a round arrived as three.

    Round 6 came as `round-6.md` (with the full P1 table), `round-6b.md` (the pin
    withdrawal) and `round-6c.md` (a short pin note mentioning `-k` in prose).
    Keying on the newest *file* parsed the note, found almost no flags, and failed
    every rip flag at once — a total-seam-break signature for what was actually a
    file-selection bug. The floor below is what makes that impossible to repeat.
    """
    files = _newest_round_files()
    assert files, "no round files found"
    # Every file in the set belongs to the same round. Via `_file_round`, because the
    # set now includes attached artifacts and the LAP parser returns None for those —
    # reading it with the lap parser alone made this compare {None, 7} and fail on a
    # correctly-grouped round.
    numbers = {_file_round(p) for p in files}
    assert len(numbers) == 1, f"files from different rounds grouped together: {files}"
    # And the union clears the flag floor even when the newest file alone does not,
    # which is the whole point. Asserted as a comparison so it cannot pass by the
    # amendment happening to contain a table.
    union = _their_flags(_newest_inbound_text())
    newest_alone = _their_flags(files[-1].read_text(encoding="utf-8"))
    assert len(union) >= _MIN_PUBLISHED_FLAGS, (
        f"the round's union lists only {len(union)} flags"
    )
    assert len(union) >= len(newest_alone), (
        "reading the whole round found fewer flags than its newest file — the "
        "union is losing information"
    )


def test_a_round_that_says_the_contract_is_unchanged_does_not_break_the_check() -> None:
    """Round 7's regression.

    "The contract is unchanged" is a complete answer, and round 7 gave it in prose
    while omitting the provider contract entirely. Keying strictly on the newest
    round then parsed a file with no flag table and failed *every* rip flag at
    once — which reads as a catastrophic seam break rather than as a round that
    did not restate something that had not moved.

    Asserted two ways so this cannot pass vacuously: the table actually used must
    clear the published-table floor, and the label must name a round that has one.
    """
    files = _newest_round_files()
    assert files, "no round files found"
    used = _their_flags(_newest_inbound_text())
    assert len(used) >= _MIN_PUBLISHED_FLAGS, (
        f"fell back to a document with only {len(used)} flags — the fallback found "
        "no published table at all"
    )
    # And it is honest about which round it read, so a failure is diagnosable.
    label = _newest_inbound_label()
    assert "round-" in label
    # **The assertion here used to be `used_round <= newest_on_disk`, which CANNOT
    # FAIL** — the used round is drawn from the on-disk set, so it is ≤ the maximum by
    # construction. *"Can this check be satisfied by finding nothing?"* It could be
    # satisfied by anything at all. Worse, both sides of it were computed with
    # `_ROUND_NAME`, the grandfathered regex, so `newest_on_disk` read **6** while
    # round 7 was on lap 21 — the test written to catch the fallback going stale had
    # inherited the same blind spot as the code it was checking, which is the
    # shared-ancestor failure this project has now hit from a fourth direction.
    #
    # Replaced with a RATCHET: the table actually used may not come from a round older
    # than `_TABLE_ROUND_FLOOR`, and the gap to the newest inbound round is asserted
    # against a recorded number so it can shrink but never silently grow.
    used_round = _file_round(files[0])
    assert used_round is not None
    assert used_round >= _TABLE_ROUND_FLOOR, (
        f"the flag table is being read from round {used_round}, older than the "
        f"recorded floor {_TABLE_ROUND_FLOOR} — the input half of the seam has gone "
        f"backwards. Label: {label}"
    )
    assert _newest_inbound_round() - used_round <= _MAX_TABLE_LAG, (
        f"the newest inbound round is {_newest_inbound_round()} but the flag table "
        f"read is round {used_round}'s — a lag of "
        f"{_newest_inbound_round() - used_round}, past the recorded "
        f"{_MAX_TABLE_LAG}. Ask the fork to publish the P1 table (or commit "
        f"PROVIDER-CONTRACT.md here) for the current round: an argv check against a "
        f"stale table is how the -V blocker survived a round of 'verification'."
    )


def test_the_round_grouping_can_see_the_NEWEST_inbound_round() -> None:
    """**REGRESSION for the naming migration, and the bug was in this file.**

    `_newest_round_files` grouped with `handshake._ROUND_NAME` — the *grandfathered*
    `round-6` / `round-6b` regex, which does not match `round-07-lap-16.md` at all. So
    from 2026-08-04 every one of round 7's inbound laps was **invisible** to the argv
    check, and it fell back to round 6's table without saying so.

    It happened to reach the same table the fixed code reaches, because none of round
    7's laps publishes a P1 table — so nothing failed, and nothing could have. That is
    the point: *a difference that changes no observable behaviour today is invisible to
    every test either side can write.*

    Asserted as "the grouping sees the newest round", not "the newest round is used" —
    falling back to an older table is legitimate (a round may say the contract is
    unchanged); being unable to *see* the newest round is not.
    """
    newest = _newest_inbound_round()
    grouped = set(_group_by_round())
    assert newest in grouped, (
        f"round {newest} is on disk but the grouping cannot see it — the round parser "
        f"here does not understand the current filename convention. Sees: "
        f"{sorted(grouped)}"
    )
    # A floor, or this passes on a directory holding one grandfathered file.
    canonical = [p for p in INBOUND.glob("round-*.md") if _HS.name_round_and_lap(p)]
    assert len(canonical) >= 5, (
        f"only {len(canonical)} canonically-named inbound files — with too few, the "
        "grandfathered regex would have worked and this test proves nothing"
    )


def test_the_table_we_check_against_is_the_current_rounds_own() -> None:
    """The blocker that held our handshake verdict at HOLD for three laps, as a test.

    Every round-7 lap up to 25 cited `PROVIDER-CONTRACT.md @ <commit>` in the *fork's*
    repository. We did not hold that file, so this check read **round 6b's** table — and
    said so out loud rather than falling back silently, which is the only reason anyone
    knew. Lap 25 shipped the contract as an attached artifact.

    Two assertions, because either alone can be satisfied by the wrong thing:

    * the table comes from the newest inbound round, not a fallback, and
    * the provider contract is actually among the files read.

    The second is the one that matters. A lap file that merely *mentions* enough flags in
    prose could clear the first — which is what the flag floor was already there for.
    """
    files = _newest_round_files()
    rounds = {_file_round(p) for p in files}
    newest = _newest_inbound_round()
    # A fallback is permitted exactly as far as `_MAX_TABLE_LAG` records, and no
    # further. **One number, one place**: this used to assert strict equality while
    # `_MAX_TABLE_LAG` allowed a lag, so the two checks could disagree about the
    # same situation — and when round 9 opened without a contract attached, they
    # did. Two checks that can disagree about one fact is the shape that put a
    # stale flag table past a round of "verification" in the first place.
    behind = {newest - r for r in rounds if r is not None}
    assert behind and max(behind) <= _MAX_TABLE_LAG, (
        f"the flag table came from round(s) {rounds}, {max(behind) if behind else '?'} "
        f"behind the newest ({newest}), past the recorded lag {_MAX_TABLE_LAG} — "
        "this is the silent-fallback case"
    )
    assert any("provider-contract" in p.name for p in files), (
        "no provider contract among the files read, so the table is being taken from "
        f"prose in the lap files: {[p.name for p in files]}"
    )
    # FLOOR: it must be a real table, not a handful of flags mentioned in passing.
    their = _newest_inbound_flags()
    assert len(their) >= 60, (
        f"only {len(their)} flag spellings parsed — a 42-row table publishes both a "
        "short and a long form for nearly every row, so this is not the whole table"
    )


def test_the_provider_contract_resolver_is_lap_aware() -> None:
    """**The reason `_lap_path_of` exists, as a test.**

    An artifact carries no wire header and its name is not the canonical
    `round-NN-lap-LL` form, so `handshake.sort_key` reads every one of them as
    `(0, 1, stem)` — a bucket in which a round-12 contract sorts *below* a round-1
    lap file. Resolving through the lap the artifact names puts the shared parser
    back in charge.

    Asserted three ways so it cannot pass by accident: the naive key really is
    degenerate (or this helper is unnecessary and should go), the resolved key is
    the artifact's own round and lap, and the contract chosen is the newest round's.
    """
    contract = newest_provider_contract()
    assert "provider-contract" in contract.name

    # 1. The naive key is degenerate — proving the helper is load-bearing rather
    #    than decorative. If this ever fails, artifacts have grown a wire header
    #    and `_lap_path_of` can be deleted.
    assert _HS.sort_key(contract)[0] == 0, (
        f"{contract.name} now resolves a round without help: {_HS.sort_key(contract)}"
    )

    # 2. The lap-aware key agrees with the artifact's name.
    round_no, lap_no, _ = _HS.sort_key(_lap_path_of(contract))
    assert (round_no, lap_no) == (
        _file_round(contract),
        int(re.search(r"-lap-(\d+)-", contract.name).group(1)),  # type: ignore[union-attr]  # name checked below
    ), f"{contract.name} orders as round {round_no} lap {lap_no}"

    # 3. And it is the newest round's, within the recorded lag.
    assert _newest_inbound_round() - round_no <= _MAX_TABLE_LAG, (
        f"the newest provider contract is round {round_no}'s but the newest inbound "
        f"round is {_newest_inbound_round()}, past the recorded {_MAX_TABLE_LAG}"
    )

    # FLOOR: more than one contract on disk, or "the newest" compares nothing.
    contracts = list(_ARTIFACTS.glob("round-*-provider-contract-*.md"))
    assert len(contracts) >= 2, f"only {len(contracts)} provider contract(s) committed"


# --- the JSON reader, held -------------------------------------------------------

#: `.37`'s contract, the first filed with its `.json` (our round 44 lap 2 S15).
_DOT37_CONTRACT: Path = _ARTIFACTS / "round-44-lap-05-provider-contract-g01fbb78.md"
#: The newest round's contract, with its `.json`: `.42`'s from 2026-12-29, round
#: 49's build under review; before it `.41`'s from 2026-12-27, round
#: 48's build under review (the fork's round 48 lap 1), `.40`'s before.
_NEWEST_CONTRACT: Path = _ARTIFACTS / "round-48-lap-09-provider-contract-g153d790.md"


def _dot37_json() -> dict[str, object]:
    """`.37`'s JSON, parsed afresh for each caller to change."""
    data = json.loads(_DOT37_CONTRACT.with_suffix(".json").read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _options(data: dict[str, object]) -> list[object]:
    """The document's ``options`` list, asserted to be one."""
    options = data["options"]
    assert isinstance(options, list)
    return options


def _step(cursor: object, key: str | int) -> object:
    """One step into a parsed JSON document, by key or index."""
    if isinstance(cursor, dict):
        return cursor[key]
    assert isinstance(cursor, list) and isinstance(key, int), (cursor, key)
    return cursor[key]


def test_the_newest_contract_is_read_from_its_json() -> None:
    """The promise, as a test: the newest round's flags come from its JSON (`.42`'s
    from 2026-12-29, `.41`'s
    from 2026-12-27, `.40`'s from 2026-12-23, `.39`'s from 2026-12-16, `.38`'s from 2026-12-09, `.37`'s before), which is clean under format 1, and an option
    only the JSON names reaches the set."""
    files = _newest_round_files()
    assert _NEWEST_CONTRACT in files, [p.name for p in files]
    assert contract_json_of(_NEWEST_CONTRACT) is not None
    data, problems = parse_provider_contract_json(
        _NEWEST_CONTRACT.with_suffix(".json").read_text(encoding="utf-8")
    )
    assert problems == []
    assert isinstance(data, dict) and len(_options(data)) >= 40  # floor: 57 today
    flags = contract_flags(_NEWEST_CONTRACT)
    assert len(flags) >= _MIN_PUBLISHED_FLAGS
    assert flags <= _newest_inbound_flags()
    extra = _dot37_json()
    _options(extra).append(
        {
            "long": "--only-in-the-json",
            "short": None,
            "takes_value": False,
            "type": "bool",
            "range": None,
            "default": None,
            "path": "other",
            "help": "a probe of the reader",
        }
    )
    assert provider_contract_json_problems(extra) == []
    spellings = {s for o in _options(extra) for s in _json_option_spellings(o)}
    assert "--only-in-the-json" in spellings
    assert "--only-in-the-json" not in _their_flags(
        _DOT37_CONTRACT.read_text(encoding="utf-8")
    )


def test_contract_flags_takes_the_json_over_the_table(tmp_path: Path) -> None:
    """Which file decides, shown on copies: with an option added only to the JSON,
    `contract_flags` names it, so the JSON was read and the table was not; and a
    JSON that breaks format 1 fails the read, naming the field, instead of quietly
    falling back to the table."""
    md = tmp_path / _DOT37_CONTRACT.name
    md.write_text(_DOT37_CONTRACT.read_text(encoding="utf-8"), encoding="utf-8")
    data = _dot37_json()
    _options(data).append(
        {
            "long": "--only-in-the-json",
            "short": None,
            "takes_value": False,
            "type": "bool",
            "range": None,
            "default": None,
            "path": "other",
            "help": "a probe of the reader",
        }
    )
    md.with_suffix(".json").write_text(json.dumps(data), encoding="utf-8")
    assert "--only-in-the-json" in contract_flags(md)
    assert "--only-in-the-json" not in _their_flags(md.read_text(encoding="utf-8"))
    _set(("options", 0, "type"), "enum")(data)
    md.with_suffix(".json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(AssertionError, match=r"options\[0\]\.type"):
        contract_flags(md)
    # And with no JSON beside it, the same copy is read from its table.
    md.with_suffix(".json").unlink()
    assert contract_flags(md) == _their_flags(md.read_text(encoding="utf-8"))


def test_the_json_and_the_table_beside_it_name_the_same_flags() -> None:
    """For every contract filed with both, the JSON and the Markdown P1 agree on the
    spellings: the fork generates both from one source (their round 44 lap 3 S15),
    so a disagreement is a generator defect to report, or a misread of ours."""
    pairs = [
        md
        for md in sorted(_ARTIFACTS.glob("round-*-provider-contract-*.md"))
        if contract_json_of(md) is not None
    ]
    assert pairs, "no contract is filed with its JSON; the reader is untested"
    for md in pairs:
        assert contract_flags(md) == _their_flags(md.read_text(encoding="utf-8")), (
            md.name
        )


def test_a_contract_without_json_is_still_read_from_its_table() -> None:
    """`.36` shipped no JSON, and `.35`, `FORK_PIN`, neither; their tables are read as
    before, and each still lists `--consumer` and `-Y`, which every rip and every
    log check sends."""
    for name in (
        "round-42-lap-01-provider-contract-g11c2d91.md",  # .35
        "round-43-lap-05-provider-contract-g93422c9.md",  # .36
    ):
        path = _ARTIFACTS / name
        assert contract_json_of(path) is None, name
        flags = contract_flags(path)
        assert flags == _their_flags(path.read_text(encoding="utf-8"))
        assert len(flags) >= _MIN_PUBLISHED_FLAGS, name
        assert "--consumer" in flags and "-Y" in flags, name


def _set(path: tuple[str | int, ...], value: object) -> Callable[[object], None]:
    """A change to `.37`'s document: ``value`` at ``path`` (keys and indexes)."""

    def change(doc: object) -> None:
        for key in path[:-1]:
            doc = _step(doc, key)
        last = path[-1]
        if isinstance(doc, dict):
            doc[last] = value
        else:
            assert isinstance(doc, list) and isinstance(last, int)
            doc[last] = value

    return change


def _drop(path: tuple[str | int, ...]) -> Callable[[object], None]:
    """A change to `.37`'s document: the key at ``path`` removed."""

    def change(doc: object) -> None:
        for key in path[:-1]:
            doc = _step(doc, key)
        assert isinstance(doc, dict)
        del doc[path[-1]]

    return change


#: Each rule the validator holds, broken once (and one legal change), as
#: ``(change, the words a problem must carry)``; ``None`` means no problem.
_BREAKAGES: list[tuple[Callable[[object], None], str | None]] = [
    (_set(("contract",), 2), "contract is 2"),
    (_set(("contract",), True), "contract is True"),
    (_drop(("generated_from",)), "generated_from"),
    (_set(("options",), []), "options is not a non-empty list"),
    (_set(("options", 0, "long"), "help"), "options[0].long"),
    (_set(("options", 0, "short"), "-h"), "options[0].short"),
    (_set(("options", 0, "short"), None), None),  # still named by --help
    (_set(("options", 0, "takes_value"), "no"), "takes_value"),
    (_set(("options", 0, "type"), "enum"), "options[0].type"),
    (_set(("options", 0, "takes_value"), True), "is type bool but"),
    (_set(("options", 2, "range"), [5, 1]), "has low above high"),
    (_set(("options", 2, "range"), [0, float("nan")]), "has low above high"),
    (_set(("options", 2, "range"), [0]), "options[2].range"),
    (_set(("options", 2, "range"), [0, 9]), "has a range but is type"),
    (_set(("options", 0, "default"), 0), "options[0].default"),
    (_set(("options", 0, "path"), "rips"), "options[0].path"),
    (_drop(("options", 0, "help")), "lacks help"),
    (_set(("options", 1, "short"), "h"), "repeats -h"),
    (_set(("options", 1), 7), "is a int, not an object"),
]


def test_the_breakage_table_covers_every_rule() -> None:
    """Floor for the sweep below: one case per rule the validator holds, so the
    sweep cannot pass by finding an empty table."""
    assert len(_BREAKAGES) >= 18, len(_BREAKAGES)
    assert sum(expected is None for _, expected in _BREAKAGES) == 1


@pytest.mark.parametrize(("change", "expected"), _BREAKAGES)
def test_each_way_a_contract_json_can_break_is_named(
    change: Callable[[object], None], expected: str | None
) -> None:
    """Every rule the validator holds, each broken once on `.37`'s real document, so
    a check that finds nothing cannot pass for one that looked; and one change that
    is legal, which must stay clean. (`options[0]` is `--help`, `options[1]`
    `--version`, `options[2]` `--device`, a string with no range.)"""
    data = _dot37_json()
    assert provider_contract_json_problems(data) == []  # the positive control
    change(data)
    problems = provider_contract_json_problems(data)
    if expected is None:
        assert problems == []
    else:
        assert any(expected in p for p in problems), problems


def test_a_missing_entry_name_is_named() -> None:
    """Both spellings null: the entry names no option at all."""
    data = _dot37_json()
    _set(("options", 0, "long"), None)(data)
    _set(("options", 0, "short"), None)(data)
    assert any("names no option" in p for p in provider_contract_json_problems(data))


def test_text_that_is_not_json_is_a_problem_not_a_crash() -> None:
    assert parse_provider_contract_json("{")[1]
    assert parse_provider_contract_json("[" * 100_000)[1]  # the decoder's recursion
    assert parse_provider_contract_json("[]") == (
        [],
        ["the document is a list, not an object"],
    )
    assert parse_provider_contract_json("null")[1]


_JSON_VALUES = st.recursive(
    st.none()
    | st.booleans()
    | st.integers()
    | st.floats(allow_nan=True)
    | st.text(max_size=12),
    lambda children: (
        st.lists(children, max_size=4)
        | st.dictionaries(st.text(max_size=12), children, max_size=4)
    ),
    max_leaves=20,
)

#: The names the validator reads, so the damage below reaches its own branches
#: rather than a key it never looks at.
_KNOWN_FIELDS = st.sampled_from(
    sorted(_JSON_OPTION_KEYS | {"contract", "generated_from", "options"})
)


@settings(max_examples=300, suppress_health_check=[HealthCheck.too_slow])
@given(data=_JSON_VALUES)
def test_the_json_validator_never_raises(data: object) -> None:
    """Any JSON value: a list of problems, never an exception."""
    problems = provider_contract_json_problems(data)
    assert isinstance(problems, list) and all(isinstance(p, str) for p in problems)


@settings(max_examples=300, suppress_health_check=[HealthCheck.too_slow])
@given(
    index=st.integers(min_value=0, max_value=200),
    field=_KNOWN_FIELDS,
    value=_JSON_VALUES,
    top_level=st.booleans(),
)
def test_the_json_validator_never_raises_on_a_damaged_real_document(
    index: int, field: str, value: object, top_level: bool
) -> None:
    """`.37`'s document with one field, of one entry or of the document, replaced by
    anything: still a list of problems. Seeded from the real file so the deep
    branches (ranges, duplicates, type agreement) are reached, not only the guards."""
    data = _dot37_json()
    options = _options(data)
    if top_level:
        data[field] = value
    else:
        _set(("options", index % len(options), field), value)(data)
    problems = provider_contract_json_problems(data)
    assert isinstance(problems, list) and all(isinstance(p, str) for p in problems)
    for option in options:
        assert isinstance(_json_option_spellings(option), list)


@settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
@given(text=st.text(max_size=200))
def test_parsing_contract_json_text_never_raises(text: str) -> None:
    """Any text: a document and problems, never an exception."""
    _data, problems = parse_provider_contract_json(text)
    assert isinstance(problems, list)
