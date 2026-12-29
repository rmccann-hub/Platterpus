"""``PIN_UNDER_REVIEW`` must track the newest inbound handshake round, or a release
the fork published after it.

**Two sources since 2026-09-30.** Until then only a lap named the build under review.
That day the operator chose that the fork holds its round 30 lap 1 until the Full run
on `.19` exists, so the build was named first by the fork's published
``release-manifest.json``, filed byte-exact under ``tests/fixtures/``. The manifest
counts only while it publishes a commit no lap names, on the authority of a round at
least as new as the newest lap's; once a lap names the commit, the lap is the source
again. :func:`_under_review_source` makes that choice once, for every test here.

**Why this file exists.** The constant it guards spent five rounds at a
round-7 value, with the comment above it still reading *"round 7 is open"*. The
consequence was not a crash: `handshake_approval._why_this_build_is_here`
returned an empty string for the build under review, so a rip against it reported
a bare *"NOT the build this Platterpus was verified against"* with no reason —
which is the *"every word accurate, and the user is left thinking something
broke"* shape that function was written to remove. The mechanism worked
throughout; its input had rotted.

`CLAUDE.md`: *a comment where a check belongs is not a fix*, and a value that
goes stale invisibly needs a sweep. The value has to be a constant rather than a
runtime read, because ``docs/`` is not shipped inside an AppImage — so the check
is a test that derives the expected value from the committed round files and
refuses a constant that lags them. Same pattern as
``tests/test_verify_log_support.py``, which derives its capability set from the
committed inbound flag tables rather than trusting a hand-kept list.

**It is deliberately one-directional about capabilities.** The pin an open round
*proposes* is not a build whose flags we have been handed a table for, so it must
NOT appear in either capability set — the tri-state exists to answer "we do not
know" rather than guess. That absence is asserted here too, because it is the
half a future reader is most likely to "fix" by adding a row.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import pytest

from platterpus.deps import fork_source

_REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
_INBOUND: Final[Path] = _REPO_ROOT / "docs" / "handshake" / "inbound"
_FIXTURES: Final[Path] = _REPO_ROOT / "tests" / "fixtures"

#: Each filed fork manifest, by the sha256 of the bytes their tree held at the commit
#: in its name. Filed byte-exact, so a hand edit to make a test pass is refused.
_FILED_MANIFESTS: Final[dict[str, str]] = {
    # `.42` on BETA (the other channel is `.41` at 60) (`release_seq` 61, `handshake_round` 49, `round_closed: false`),
    # 2026-12-29: round 49's subject, published at `cyanrip@e7ee14cb`.
    "fork_release_manifest_e7ee14c.json": (
        "d13898e27ae359fd7873cbce82a24708b7fea2e57e27905d04a96b634a262aa8"
    ),
    # `.41` on BOTH channels at `release_seq` 60, published inside round 48 while it is
    # open (`round_closed: false`), 2026-12-27, after our 0.7.143 read it. The first
    # build to reach stable before its round closed (TASKS R458).
    "fork_release_manifest_0747e89.json": (
        "b650f4b1798504f6b5451f51854df3e3bbf85cc9b0264e994241e37b5b59bd70"
    ),
    # `.40` on beta at `release_seq` 58, published inside round 47 while it is open
    # (`round_closed: false`), 2026-12-23, after our 0.7.141 read it; stable `.39`
    # at 57 (TASKS R423).
    "fork_release_manifest_2bba257.json": (
        "e55b02c38524e99d0d0bf5f31b88657db384d85166413f61a796e7fed84e7e78"
    ),
    # `.39` on beta at `release_seq` 56, published inside round 46 while it is open
    # (`round_closed: false`), 2026-12-17, after our 0.7.138 read it; stable `.38`
    # at 55 (TASKS R389).
    "fork_release_manifest_8ece792.json": (
        "58840a73591b1233bfdb917d2294f1e4227b3c4bd992791c3fef328418c3fb92"
    ),
    # `.38` on beta at `release_seq` 54, published inside round 45 while it is open
    # (`round_closed: false`), 2026-12-10, after our 0.7.135 read it (TASKS R343).
    "fork_release_manifest_7074c46.json": (
        "b9c540a12c2c0fceac9eec265845fff7a9343b7a5347be86d9e6837349caa1ad"
    ),
    # `.37` on beta at `release_seq` 52, published inside round 44 while it is open
    # (`round_closed: false`), 2026-12-02: the round's closing pin by their lap 5.
    "fork_release_manifest_9b99446.json": (
        "dd3fb847ec6520e24389659b1031a8e4a7e5cee472ff5f7cf91e3175e6511cbe"
    ),
    # `.36` on beta at `release_seq` 51, published on round 43's authority after it
    # closed (`round_closed: true`), 2026-11-30: round 44's subject.
    "fork_release_manifest_767ebc0.json": (
        "26c43a64685680a7d98b2deed278331287e460f8e8db4c0b34644604c0c22152"
    ),
    "fork_release_manifest_7677b3f.json": (
        "604da9a7cc1ee18b41b71d90c672940ad11f0a1c463f30f223e0a1a2ed088f96"
    ),
    # `.20` on beta alone, stable still `.19`, published inside round 30 while it
    # is open (`round_closed: false`), 2026-10-06.
    "fork_release_manifest_b62650d.json": (
        "3515e79d52abb11b653baf83e692ed6e2dd73272047e73a3926195a84115a115"
    ),
    # `.21` on both channels, published on round 30's authority after it closed
    # (`round_closed: true`), 2026-10-07: round 31's subject.
    "fork_release_manifest_edf6b2c.json": (
        "1990c02e2a033a52764dd5cd35a6d8824bc780f2a1270e224e6fe87d5f94b82c"
    ),
    # `.22` on both channels, published under v8 §6b while round 32 was being
    # opened (`round_closed: false`), 2026-10-12: round 32's subject.
    "fork_release_manifest_ca27b95.json": (
        "2b16256dd3bcbd0810b4229cff063a911725c6d0c5eddae092eb80a1d5e9fe85"
    ),
    # `.23` on beta only (`release_seq` 33, `handshake_round` 34,
    # `round_closed: false`), 2026-10-15: round 34's subject.
    "fork_release_manifest_b06d20e.json": (
        "cbf2fc91cc0bb86158ee0b4f9b9c63de6128cff8e54bafbe044986710ab65a8b"
    ),
    # `.24` on beta (`release_seq` 35, `handshake_round` 35, `round_closed: false`),
    # stable `.23` (`release_seq` 34, round 34 closed), 2026-10-16: round 35's subject.
    # `.25` on beta (`release_seq` 36, `handshake_round` 35, `round_closed: false`),
    # stable `.23` (`release_seq` 34), 2026-10-19: round 35's subject after their lap
    # 15's R4 override.
    "fork_release_manifest_44d3cf3.json": (
        "3ddacfffb7da4fc83dc107ea4a881944931789156ae42b4463e07ed5aaf588a4"
    ),
    # `.26` on beta (`release_seq` 37, `handshake_round` 36, `round_closed: false`),
    # stable `.23` (`release_seq` 34), 2026-10-21: round 36's subject, published at
    # `cyanrip@a085d19` and unchanged at the merge of their PR #57 (`32d17db`).
    "fork_release_manifest_a085d19.json": (
        "5176d2d4074a86e7e2149c4e82f62b253873e87b6aaeb9ff60d021f88262985d"
    ),
    # `.27` on beta (`release_seq` 38, `handshake_round` 36, `round_closed: false`),
    # stable `.23` (`release_seq` 34), 2026-10-26: round 36's subject from that day,
    # published at `cyanrip@a3f7043` and unchanged at the merge of their PR #61
    # (`52501ed`).
    # `.35` on beta (`release_seq` 47, `handshake_round` 41, `round_closed: false`),
    # `.32` on stable (`release_seq` 44, `round_closed: true`), 2026-11-17: published
    # at `cyanrip@d7dfec93` while round 41 was open, and round 42's subject from
    # their lap 1 (2026-11-23).
    "fork_release_manifest_d7dfec93.json": (
        "4c37f8969b8459622fff9747acda07e1dc75555c7daba2bd9e7c49cd22ac996b"
    ),
    # `.34` on beta (`release_seq` 46, `handshake_round` 41, `round_closed: false`),
    # `.32` on stable (`release_seq` 44, `round_closed: true`), 2026-11-16: round
    # 41's subject from their lap 3 (S9, accepted on our owner's word that day),
    # published at `cyanrip@d7385d18` and unchanged at their tip `c308a5fd`.
    "fork_release_manifest_d7385d18.json": (
        "8944c021b57ab30316815ad081e30a1584ef817e5be1b3a8c7d5809c0751fea2"
    ),
    # `.33` on beta (`release_seq` 45, `handshake_round` 41, `round_closed: false`),
    # `.32` on stable (`release_seq` 44, republished there at `cyanrip@f9fdd1a7`),
    # 2026-11-16: round 41's subject, published at `cyanrip@57cbf654` and unchanged
    # at their tip `3ebc5313`.
    "fork_release_manifest_57cbf654.json": (
        "05b24ce8fd0467a469137fbfb0e7cb743759f77a381d834f0c1b5c8b915a8f9b"
    ),
    # `.32` on beta (`release_seq` 43, `handshake_round` 40, `round_closed: false`),
    # stable `.23` (`release_seq` 34), 2026-11-13: round 40's subject, published at
    # `cyanrip@73cb652e` and unchanged at their tip `97bfd984`.
    "fork_release_manifest_73cb652e.json": (
        "b4692a4729d647a10b408ee710f6786b8012e8ffdda6a5feb8d5bdce96fc787b"
    ),
    # `.31` on beta (`release_seq` 42, `handshake_round` 39, `round_closed: false`),
    # stable `.23` (`release_seq` 34), 2026-11-11: round 39's subject, published at
    # `cyanrip@73f65d7f` and unchanged at their tip `62f87d01`.
    "fork_release_manifest_73f65d7f.json": (
        "50d0632837a9d3877d4233de230991dd9762c9eb894e35c5dfab259e8c559ff0"
    ),
    # `.30` on beta (`release_seq` 41, `handshake_round` 38, `round_closed: false`),
    # stable `.23` (`release_seq` 34), 2026-11-05: round 38's subject from that day,
    # published at `cyanrip@1c8099c3` and unchanged at the merge of their PR #100
    # (`581a9a78`) and at their tip `7365d16f`.
    "fork_release_manifest_1c8099c3.json": (
        "21ca6181a44d222bc492ebc3571573b1f533b961f36cc1199860bf5ea31345a7"
    ),
    # `.29` on beta (`release_seq` 40, `handshake_round` 38, `round_closed: false`),
    # stable `.23` (`release_seq` 34), 2026-11-04: round 38's subject from that day,
    # published at `cyanrip@1d7a1a4` and unchanged at the merge of their PR #92
    # (`8b891645`).
    "fork_release_manifest_1d7a1a4.json": (
        "9118adbc6cffc70ea0749d5cc8a8af32a208d351dce58f2c5e607c6244967c25"
    ),
    # `.28` on beta (`release_seq` 39, `handshake_round` 37, `round_closed: false`),
    # stable `.23` (`release_seq` 34), 2026-11-03: round 37's subject from that day,
    # published at `cyanrip@8a9a21d` and unchanged at the merge of their PR #79
    # (`70e7a71`).
    "fork_release_manifest_8a9a21d.json": (
        "cfbcd45635b48a351c8dcd8a384afeab4919ce41d2d68293aa5a39755b30fde3"
    ),
    "fork_release_manifest_a3f7043.json": (
        "c29953e094c1f157cee03718e8e4a253209a0d2f0e202f93d976aa20c40506c8"
    ),
    "fork_release_manifest_40d319c.json": (
        "170dc9d7806738ff7b4af7bdfa6ae0e2d373d928c24c4d87c4a2d57aa2125ccc"
    ),
}

#: ``HANDSHAKE-PIN: <commit>`` at column 0 of a round file's wire header. Anchored
#: to a line start and to the exact key, because ``HANDSHAKE-PIN-POLICY:`` is a
#: different (prose) field that shares the prefix — a substring match would read
#: the policy paragraph and find whatever commit it mentions first.
_PIN_LINE: Final[re.Pattern[str]] = re.compile(
    r"^HANDSHAKE-PIN:[ \t]*([0-9a-f]{7,40})\b", re.MULTILINE
)

#: Rounds before the wire header existed. Their files carry no ``HANDSHAKE-PIN:``
#: and are not evidence about the current pin either way.
_PRE_HEADER: Final[frozenset[str]] = frozenset(
    {"round-2.md", "round-3.md", "round-4.md", "round-5.md"}
)


def _round_lap(path: Path) -> tuple[int, int]:
    """``(round, lap)`` from a filename, for ordering. Unparsed sorts first."""
    match = re.search(r"round-0*(\d+)(?:-lap-0*(\d+))?", path.name)
    if match is None:
        return (-1, -1)
    return (int(match.group(1)), int(match.group(2) or 0))


def _round_of(path: Path) -> int:
    """The round number a lap belongs to, from its filename.

    Read off the name rather than the `HANDSHAKE-ROUND:` field so it works for the
    pre-header laps too, and because `_round_lap` above already establishes that
    the name is the reliable key for these files.
    """
    match = re.match(r"round-0*(\d+)", path.name)
    assert match is not None, f"unparseable lap filename: {path.name}"
    return int(match.group(1))


def _inbound_rounds() -> list[Path]:
    """Every inbound round file, oldest first. Excludes the superseded folder."""
    return sorted(
        (
            p
            for p in _INBOUND.glob("round-*.md")
            if p.is_file() and p.name not in _PRE_HEADER
        ),
        key=_round_lap,
    )


@dataclass(frozen=True)
class UnderReviewSource:
    """What names the build under review, and what it says about it."""

    pin: str
    round: int
    version: str | None  # None: read it from the lap's own banner instead
    declares_test_pin: bool | None  # None: read it from the lap
    lap: Path | None  # the lap, when a lap is the source
    manifest: str | None  # the filed manifest's name, when it is the source
    # The `+platterpus.N` of a build under test the lap names in its PIN-POLICY
    # (round 45's (A)), whose version the lap's banner does not carry.
    under_test_number: int | None = None


def _newest_manifest() -> dict[str, object] | None:
    """The filed fork manifest with the highest ``latest_seq``, or None."""
    documents = [
        json.loads((_FIXTURES / name).read_text(encoding="utf-8"))
        for name in _FILED_MANIFESTS
    ]
    return max(documents, key=lambda d: int(d["latest_seq"]), default=None)


def _choose_source(
    laps: list[tuple[int, str, Path]],
    manifest: dict[str, object] | None,
    name: str,
    closed: frozenset[int] = frozenset(),
) -> UnderReviewSource:
    """The newest lap declaring a pin, unless the manifest publishes a newer build.

    ``laps`` is ``(round, declared pin, path)``, oldest first. The manifest's
    candidate is its NEWEST channel entry: the one entry when both channels name
    one build, and otherwise the entry with the highest ``release_seq``. It wins
    only when no lap names that commit and it was published on the authority of a
    round at least as new as the newest lap's (``handshake_round``). The reviewing
    round is then the next one.

    **Split channels are the normal case from round 31**, by our operator's O3
    (2026-09-30): a new fork build goes to beta until its run passes, so `.20`
    will be on beta while stable still names `.19`. Until then this refused any
    split manifest ("nothing one entry can pair"), which would have left `.20`
    unreviewed until a lap named it. A split it cannot order, because an entry
    lacks ``release_seq``, is still refused.

    **A build published inside a round that is still open is THAT round's
    subject** (2026-10-06). `.20` went to beta with `handshake_round` 30 and
    `round_closed: false`: round 30's close conditions include an acceptance run on
    the betas of both, so `.20` is reviewed by round 30's closing run. Reading every
    manifest entry as "published on the authority of a CLOSED round" credited it to
    round 31. So the reviewing round is ``handshake_round`` when the entry says
    ``round_closed: false``, and the next round otherwise (as `.19`'s entry,
    `round_closed: true` on round 29, was reviewed by round 30). An entry with no
    ``round_closed`` keeps the old reading.

    **Once the reviewing round has closed, the entry is nobody's subject**
    (2026-10-07). ``closed`` is the set of rounds our gate reports CLOSED, read off
    ``handshake.round_status()`` by :func:`_under_review_source`. `.20`'s entry still
    says ``round_closed: false`` on round 30, because a manifest records the state
    at publication and is not rewritten when the round ends. Read without the gate,
    it kept `.20` "under review in round 30" after round 30 had closed, and demanded
    a ``PIN_UNDER_REVIEW`` that made the app report a round reviewing a build when
    none was open. A closed round's own lap is the source then, and its declared
    pin is what the round approved (R4); the next round's build becomes the subject
    when its manifest or lap is filed.
    """
    assert laps, "no inbound lap declares a HANDSHAKE-PIN"
    lap_round, lap_pin, lap_path = laps[-1]
    lap_source = UnderReviewSource(lap_pin, lap_round, None, None, lap_path, None)
    if manifest is None:
        return lap_source
    channels = manifest["channels"]
    assert isinstance(channels, dict)
    entries = list(channels.values())
    if len({(str(c["commit"]), str(c["version"])) for c in entries}) == 1:
        newest = entries[0]
    elif all("release_seq" in c for c in entries):
        newest = max(entries, key=lambda c: int(c["release_seq"]))
    else:
        return lap_source  # a split we cannot order: no entry to name
    commit, version = str(newest["commit"]), str(newest["version"])
    named = any(
        pin.casefold().startswith(commit.casefold())
        or commit.casefold().startswith(pin.casefold())
        for _, pin, _ in laps
    )
    authority = int(newest["handshake_round"])
    if named or authority < lap_round:
        return lap_source
    reviewing = authority if newest.get("round_closed") is False else authority + 1
    if reviewing in closed:
        return lap_source  # the round that reviewed it has ended
    return UnderReviewSource(commit, reviewing, version, False, None, name)


#: **Round 45's (A)** (the fork's round 45 lap 5 S12, our lap 6 S6): from their
#: lap 7, ``HANDSHAKE-PIN`` names the approved pin and ``HANDSHAKE-TEST-PIN`` says
#: ``none``, and the build under test is named in ``HANDSHAKE-PIN-POLICY`` as
#: ``build under test is `.N` at `<40 hex>```, the form both sides' laps 6 to 9
#: use. Read only where the lap's TEST-PIN is ``none``, so a trial build in that
#: field is never shadowed. Until 2026-12-09 this file read ``HANDSHAKE-PIN``
#: alone, so the fork's lap 7 naming `.38` at `1a05e185` turned nothing red.
_BUILD_UNDER_TEST: Final[re.Pattern[str]] = re.compile(
    r"^HANDSHAKE-PIN-POLICY:.*?build under test is `\.(?P<n>\d+)` at "
    r"`(?P<sha>[0-9a-f]{40})`",
    re.MULTILINE,
)
_TEST_PIN_NONE: Final[re.Pattern[str]] = re.compile(
    r"^HANDSHAKE-TEST-PIN:[ \t]*none\b", re.MULTILINE
)


#: **Round 46's form** (the fork's round 46 laps 1 and 3, under their owner's
#: override of R8 point 3, `HANDSHAKE-OVERRIDE: … round 46 reviews `.39``): the
#: banner and ``HANDSHAKE-PIN`` name the approved `.38`, ``HANDSHAKE-TEST-PIN`` is
#: ``none``, and the build the round reviews is named in the verdict source, not
#: the pin policy: lap 1 *"Round 46 reviews `.39`, built for it at `ab41c79f`"*,
#: lap 3 *"`.39` is rebuilt with S44 and S45 at `b01dfff0`"*, lap 5 *"`.39` is proved
#: as a release candidate at `b01dfff0`"*. Read only where the pin-policy form is
#: absent and TEST-PIN is ``none``. Until 2026-12-16 neither form matched round
#: 46's laps, so `.39` at either commit turned nothing red. **No verb is required
#: between the build and its commit** (2026-12-17): the first version wanted
#: *built* or *rebuilt*, lap 5 said *proved*, and CI read `.38` as the build under
#: review; each lap words it its own way, so the pattern keys on the shape, the
#: build in backticks and *at* its commit, not on a word.
#: Bounded (`tests/test_regex_bounded_time.py`'s rule): the words between the
#: build and its commit are at most 80 characters, no backtick, no line break.
_BUILD_UNDER_REVIEW_IN_VERDICT: Final[re.Pattern[str]] = re.compile(
    r"^HANDSHAKE-VERDICT-SOURCE:[^\n]*?`\.(?P<n>\d{1,4})`[^`\n]{0,80}?"
    r"\bat `(?P<sha>[0-9a-f]{7,40})`",
    re.MULTILINE,
)

#: **The third form** (the fork's round 47 lap 3, 2026-12-23): the pin policy says
#: *"Round 47 reviews `.40` at `9559c6f`"* and the verdict source names no commit.
#: Round 46's laps 5 to 11 word it so as well, beside the form above, and name one
#: build in both. Bounded as the pattern above is.
_BUILD_REVIEWED_IN_POLICY: Final[re.Pattern[str]] = re.compile(
    r"^HANDSHAKE-PIN-POLICY:[^\n]*? reviews `\.(?P<n>\d{1,4})`[^`\n]{0,80}?"
    r"\bat `(?P<sha>[0-9a-f]{7,40})`",
    re.MULTILINE,
)


def _with_build_under_test(source: UnderReviewSource) -> UnderReviewSource:
    """``source``, or the build its lap says the round reviews: in the pin policy as
    the build under test, in the verdict source, or in the pin policy as reviewed."""
    if source.lap is None:
        return source
    text = source.lap.read_text(encoding="utf-8")
    named = (
        _BUILD_UNDER_TEST.search(text)
        or _BUILD_UNDER_REVIEW_IN_VERDICT.search(text)
        or _BUILD_REVIEWED_IN_POLICY.search(text)
    )
    if named is None or not _TEST_PIN_NONE.search(text):
        return source
    return UnderReviewSource(
        named.group("sha")[:7],
        source.round,
        None,
        False,
        source.lap,
        None,
        int(named.group("n")),
    )


def _under_review_source() -> UnderReviewSource:
    laps = [
        (_round_of(path), match.group(1), path)
        for path in _inbound_rounds()
        if (match := _PIN_LINE.search(path.read_text(encoding="utf-8")))
    ]
    manifest = _newest_manifest()
    name = next(
        (
            n
            for n in _FILED_MANIFESTS
            if manifest is not None
            and json.loads((_FIXTURES / n).read_text(encoding="utf-8")) == manifest
        ),
        "",
    )
    return _with_build_under_test(
        _choose_source(laps, manifest, name, _closed_rounds())
    )


def _closed_rounds() -> frozenset[int]:
    """The rounds our gate reports CLOSED, read off the tooling, not re-derived."""
    script = _REPO_ROOT / "scripts" / "handshake.py"
    spec = importlib.util.spec_from_file_location("handshake_closed_rounds", script)
    assert spec is not None and spec.loader is not None
    handshake = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = handshake
    spec.loader.exec_module(handshake)
    return frozenset(
        int(match.group(1))
        for line in handshake.round_status()
        if (match := re.match(r"round-(\d+):.*-> CLOSED", line))
    )


def test_every_filed_manifest_is_the_bytes_their_tree_held() -> None:
    for name, digest in _FILED_MANIFESTS.items():
        data = (_FIXTURES / name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == digest, name
    assert _FILED_MANIFESTS, "the floor: at least one manifest is filed"


def _manifest(
    commit: str, version: str, authority: int, seq: int = 99
) -> dict[str, object]:
    entry = {
        "commit": commit,
        "version": version,
        "handshake_round": authority,
        "release_seq": seq,
    }
    return {"latest_seq": seq, "channels": {"beta": entry, "stable": dict(entry)}}


def test_the_source_is_the_lap_until_a_newer_release_is_published() -> None:
    """The choice alone, on constructed inputs, so each arm is reached on purpose."""
    lap = Path("round-29-lap-03.md")
    laps = [(29, "51cc789", lap)]
    # A release published on round 29's authority, which no lap names: round 30's.
    newer = _choose_source(laps, _manifest("174a134", "v19", 29), "m")
    assert (newer.pin, newer.round, newer.version) == ("174a134", 30, "v19")
    assert newer.declares_test_pin is False and newer.manifest == "m"
    # Once round 30's lap names it, the lap is the source again.
    named = [*laps, (30, "174a134", Path("round-30-lap-01.md"))]
    back = _choose_source(named, _manifest("174a134", "v19", 29), "m")
    assert back.lap is not None and back.lap.name == "round-30-lap-01.md"
    # O3 (our operator, 2026-09-30): the next build goes to beta alone, so the
    # channels split and the NEWER entry, by release_seq, is the one to review.
    round_30 = [*laps, (30, "174a134", Path("round-30-lap-01.md"))]
    split = {
        "latest_seq": 30,
        "channels": {
            "beta": {
                "commit": "aaaa200",
                "version": "v20",
                "handshake_round": 30,
                "release_seq": 30,
            },
            "stable": {
                "commit": "174a134",
                "version": "v19",
                "handshake_round": 29,
                "release_seq": 29,
            },
        },
    }
    on_beta = _choose_source(round_30, split, "m")
    assert (on_beta.pin, on_beta.round, on_beta.version) == ("aaaa200", 31, "v20")
    # The same beta published INSIDE round 30 while it is open (`.20`, 2026-10-06):
    # round 30's own closing run reviews it, not round 31. Stated `true`, the next
    # round, as before.
    for closed, reviewing in ((False, 30), (True, 31)):
        stated = {
            "latest_seq": 30,
            "channels": {
                "beta": {
                    "commit": "aaaa200",
                    "version": "v20",
                    "handshake_round": 30,
                    "release_seq": 30,
                    "round_closed": closed,
                },
                "stable": {
                    "commit": "174a134",
                    "version": "v19",
                    "handshake_round": 29,
                    "release_seq": 29,
                    "round_closed": True,
                },
            },
        }
        got = _choose_source(round_30, stated, "m")
        assert (got.pin, got.round) == ("aaaa200", reviewing), closed
        # Once our gate reports the reviewing round CLOSED, the entry is nobody's
        # subject and the lap is the source again (`.20` after round 30 closed,
        # 2026-10-07). A closed round other than the reviewing one changes nothing.
        ended = _choose_source(round_30, stated, "m", frozenset({reviewing}))
        assert ended.lap is not None and ended.pin == "174a134", closed
        other = _choose_source(round_30, stated, "m", frozenset({reviewing - 1}))
        assert (other.pin, other.round) == ("aaaa200", reviewing), closed
    # The same split once a lap names the beta build: the lap.
    named_beta = [*round_30, (31, "aaaa200", Path("round-31-lap-01.md"))]
    assert _choose_source(named_beta, split, "m").lap is not None
    # A split whose newer entry is the one a lap already names: the lap.
    channels = split["channels"]
    assert isinstance(channels, dict)
    reversed_split = {
        **split,
        "channels": {"beta": channels["stable"], "stable": channels["stable"]},
    }
    assert _choose_source(round_30, reversed_split, "m").lap is not None
    # A manifest that is the lap's own build, an older round's, or a split it
    # cannot order (no release_seq): the lap.
    for stale in (
        _manifest("51cc789", "v18", 28),
        _manifest("e0471f4", "v17", 27),
        {
            **_manifest("174a134", "v19", 29),
            "channels": {
                "beta": {"commit": "174a134", "version": "v19", "handshake_round": 29},
                "stable": {
                    "commit": "51cc789",
                    "version": "v18",
                    "handshake_round": 28,
                },
            },
        },
    ):
        assert _choose_source(laps, stale, "m").lap == lap, stale
    assert _choose_source(laps, None, "").lap == lap


def test_every_description_of_the_derivation_names_both_sources() -> None:
    """The verb's comment, the runner's docstring and this file each describe how
    `PIN_UNDER_REVIEW` is derived, and the derivation has two sources: the newest
    inbound lap, or a newer filed release manifest (`_choose_source`).

    When the manifest source was added, the verb's comment and this file were
    updated and the runner's docstring kept saying "the newest inbound lap" alone
    (the fork's round 30 lap 3 S6). Each description must name both.
    """
    import inspect

    from platterpus.uiscript import runner, verbs

    descriptions = {
        "runner._do_expect_ripper_under_test": inspect.getdoc(
            runner.ScriptRunner._do_expect_ripper_under_test
        )
        or "",
        "verbs.py (the verb's comment)": Path(verbs.__file__).read_text("utf-8"),
    }
    assert len(descriptions) >= 2, "fewer than two descriptions: nothing compared"
    for where, text in descriptions.items():
        # Comment markers out, then whitespace collapsed, so a phrase wrapped
        # across `# ` lines reads as one.
        flat = " ".join(re.sub(r"(?m)^\s*#+", " ", text).split())
        assert "PIN_UNDER_REVIEW" in flat, f"{where} no longer describes it"
        # The phrase, not the word: "manifest" alone is satisfied by the
        # docstring's unrelated mention of `release-manifest.json`, which is how
        # the first version of this test passed with the stale sentence restored.
        assert "newest inbound" in flat and "newer filed release manifest" in flat, (
            f"{where} names one source of the derivation, not both"
        )


def test_there_are_inbound_rounds_with_wire_headers() -> None:
    """The floor. Without it a glob that matched nothing would pass every
    assertion below, and this file would be decoration — which is precisely the
    failure mode it was written to prevent, so it does not get to have it."""
    rounds = _inbound_rounds()
    assert len(rounds) >= 5, f"only found {[p.name for p in rounds]}"
    with_pins = [p for p in rounds if _PIN_LINE.search(p.read_text(encoding="utf-8"))]
    assert len(with_pins) >= 3, (
        f"only {len(with_pins)} inbound rounds declare a HANDSHAKE-PIN, so the "
        f"derivation below has almost nothing to derive from: "
        f"{[p.name for p in with_pins]}"
    )


def test_round_46s_form_reads_the_build_each_filed_lap_names() -> None:
    """Round 46's laps name the build under review in the verdict source, each in
    its own words; the pattern reads both, from the filed bytes, and never in a
    lap that states the pin-policy form (2026-12-16, TASKS R372)."""
    expected = {
        "round-46-lap-01.md": ("39", "ab41c79f"),
        "round-46-lap-03.md": ("39", "b01dfff0"),
        "round-46-lap-05.md": ("39", "b01dfff0"),
        "round-47-lap-01.md": ("40", "9559c6f"),
        "round-48-lap-01.md": ("41", "178ed48"),
    }
    for name, (number, sha) in expected.items():
        text = (_INBOUND / name).read_text(encoding="utf-8")
        found = _BUILD_UNDER_REVIEW_IN_VERDICT.search(text)
        assert found is not None, f"{name}: the verdict source names no build"
        assert (found.group("n"), found.group("sha")) == (number, sha), name
        assert _BUILD_UNDER_TEST.search(text) is None, name
    # The round 45 lap whose pin policy names its build is not read this way.
    lap9 = (_INBOUND / "round-45-lap-09.md").read_text(encoding="utf-8")
    assert _BUILD_UNDER_TEST.search(lap9) is not None


def test_the_pin_policys_reviewed_build_is_read_and_agrees_with_the_other_form() -> (
    None
):
    """Round 47 lap 3 names its build only in the pin policy; round 46's laps 5 to
    11 name one there and one in the verdict source, and the two are the same."""
    text = (_INBOUND / "round-47-lap-03.md").read_text(encoding="utf-8")
    assert _BUILD_UNDER_REVIEW_IN_VERDICT.search(text) is None
    found = _BUILD_REVIEWED_IN_POLICY.search(text)
    assert found is not None and found.group("n", "sha") == ("40", "9559c6f")
    compared = 0
    for lap in ("05", "07", "09", "11"):
        text = (_INBOUND / f"round-46-lap-{lap}.md").read_text(encoding="utf-8")
        policy = _BUILD_REVIEWED_IN_POLICY.search(text)
        assert policy is not None and policy.group("n", "sha") == ("39", "b01dfff0")
        verdict = _BUILD_UNDER_REVIEW_IN_VERDICT.search(text)
        if verdict is not None:
            compared += 1
            # Seven characters, as `_with_build_under_test` keeps: lap 7 writes the
            # one build short in one field and longer in the other.
            assert verdict.group("n") == policy.group("n"), lap
            assert verdict.group("sha")[:7] == policy.group("sha")[:7], lap
    assert compared, "no lap names its build both ways, so nothing was compared"
    # A lap that says what it reviews without a commit names no build here.
    lap1 = (_INBOUND / "round-47-lap-01.md").read_text(encoding="utf-8")
    assert _BUILD_REVIEWED_IN_POLICY.search(lap1) is None


def test_the_pin_under_review_matches_the_newest_inbound_round() -> None:
    """**The check that would have caught five rounds of staleness.**

    Reads the newest inbound round file's own ``HANDSHAKE-PIN:`` header and
    compares it to the constant. Derived from the artifact, not from anyone's
    memory of it — `CLAUDE.md`: *when a committed artifact can settle a question,
    the test should read the artifact.*
    """
    source = _under_review_source()
    declared = source.pin
    where = source.lap.name if source.lap is not None else source.manifest

    assert fork_source.PIN_UNDER_REVIEW.casefold() == declared.casefold(), (
        f"PIN_UNDER_REVIEW is {fork_source.PIN_UNDER_REVIEW!r} but the newest "
        f"source ({where}) names {declared!r}.\n\n"
        f"Update the constant in src/platterpus/deps/fork_source.py. Do NOT also "
        f"add it to BUILD_TAGS_ACCEPTING_CONSUMER_FLAG or "
        f"BUILD_TAGS_ACCEPTING_VERIFY_LOG — see the next test for why.\n\n"
        f"When this is stale, `handshake_approval._why_this_build_is_here` returns "
        f"an empty string for the build under review, so a rip against it reports "
        f"'NOT the build this Platterpus was verified against' with no reason at "
        f"all."
    )


def _newest_pin_declaring_lap() -> Path:
    newest = next(
        (
            path
            for path in reversed(_inbound_rounds())
            if _PIN_LINE.search(path.read_text(encoding="utf-8"))
        ),
        None,
    )
    assert newest is not None, "no inbound round declares a HANDSHAKE-PIN"
    return newest


def test_the_pin_under_review_ROUND_matches_the_newest_inbound_round() -> None:
    """``PIN_UNDER_REVIEW_ROUND`` is stated; this holds it to the record, so the
    predicate below cannot be steered by a round number nobody updated."""
    source = _under_review_source()
    assert fork_source.PIN_UNDER_REVIEW_ROUND == source.round, (
        f"PIN_UNDER_REVIEW_ROUND is {fork_source.PIN_UNDER_REVIEW_ROUND} but the "
        f"newest source ({source.lap or source.manifest}) gives round {source.round}"
    )


def test_a_round_is_reviewing_a_build_exactly_when_the_gate_says_one_is_open() -> None:
    """TASKS R162: the app's answer, held to the round record.

    The app compares its two pins, because the round record does not ship in it.
    Each pin is held to the record above, and this holds the ANSWER: true exactly
    when the round that names the build is one our gate does not report closed, and
    that build is not the approved one already."""
    source = _under_review_source()
    is_open = source.round not in _closed_rounds()
    another_build = not fork_source.same_commit(source.pin, fork_source.FORK_PIN)
    assert fork_source.a_round_is_reviewing_a_build() is (is_open and another_build), (
        f"round {source.round} is {'open' if is_open else 'closed'} on {source.pin} "
        f"and the approved build is {fork_source.FORK_PIN}"
    )


def test_the_rig_installs_a_test_pin_ONLY_when_the_open_round_declares_one() -> None:
    """The relation between the predicate and the record, not the predicate alone.

    Found 2026-09-23 when round 24 opened on `3e01bb3` with `HANDSHAKE-TEST-PIN:
    none`: `rig_installs_the_test_pin()` compared the two pins and nothing else,
    `FORK_TEST_PIN` still held round 21's `3952c03`, and so it returned True —
    `--install-ripper list` would have marked a build two rounds retired
    "INSTALL THIS ONE" for a `.14` rig session. Moving `PIN_UNDER_REVIEW` is what
    unblocked it: a state the old pin never reached.

    So: when a round is open, the predicate must equal "the newest lap of that
    round declares a real test pin", read off the lap itself.
    """
    if not fork_source.a_round_is_reviewing_a_build():
        assert not fork_source.rig_installs_the_test_pin()
        return
    source = _under_review_source()
    if source.lap is None:
        # A published release no lap names yet: nothing declares a test pin for it.
        assert source.declares_test_pin is False
        assert not fork_source.rig_installs_the_test_pin(), (
            f"{source.manifest} names {source.pin} and no lap declares a test pin "
            "for it, but rig_installs_the_test_pin() is True"
        )
        return
    newest = source.lap
    text = newest.read_text(encoding="utf-8")
    match = re.search(r"^HANDSHAKE-TEST-PIN:[ \t]*(\S+)", text, re.M)
    declares_one = bool(match) and match.group(1).strip("*`.,;").lower() != "none"
    assert fork_source.rig_installs_the_test_pin() is declares_one, (
        f"{newest.name} {'declares' if declares_one else 'declares NO'} test pin "
        f"({match.group(0) if match else 'field absent'}), but "
        f"rig_installs_the_test_pin() is {fork_source.rig_installs_the_test_pin()} — "
        "the rig would be pointed at the wrong build"
    )


def test_a_capability_claim_for_the_build_under_review_is_backed_by_a_table() -> None:
    """A capability row needs a PUBLISHED FLAG TABLE behind it — checked, not assumed.

    **This replaces a test that asserted the pin under review claims no
    capability at all**, and the replacement is that test's own escape clause
    firing for the first time. Its docstring said the rows *"go in when it becomes
    a release or a declared test pin, at which point there is a published table to
    derive them from."* Round 14's pin is a release (`release_seq` 20, the `beta`
    channel resolves to it) and the fork ships a generated flag table with every
    lap, so both halves of that condition are met.

    Keeping the old assertion would have kept a real defect: the 2026-08-24 rig
    run produced **nine rips, every one logging** `Consumer: not identified (no
    --consumer given)` — in the round whose entire subject is provenance on a
    released pair — because `--consumer` is gated on a set the under-review build
    was forbidden from joining.

    So the property moves from *"make no claim"* to *"make no UNBACKED claim"*,
    and it is checked against the **artifact**: the newest provider contract filed
    under `docs/handshake/inbound/artifacts/` must actually list the flag. That is
    stronger than the rule it replaces — the old one could only ever say "not
    yet", and this one fails if we invent a capability the fork never published.

    Tri-state is untouched: a build absent from a set still answers
    ``not determined`` rather than ``False``.
    """
    contracts = sorted(
        (_REPO_ROOT / "docs" / "handshake" / "inbound" / "artifacts").glob(
            "*provider-contract*.md"
        )
    )
    assert contracts, "no provider contract is filed — this check measures nothing"
    published = contracts[-1].read_text(encoding="utf-8")

    tag = f"{fork_source.FORK_BRANCH}-g{fork_source.PIN_UNDER_REVIEW}"
    claims = {
        "--consumer": tag in fork_source.BUILD_TAGS_ACCEPTING_CONSUMER_FLAG,
        "--verify-log": tag in fork_source.BUILD_TAGS_ACCEPTING_VERIFY_LOG,
    }
    assert any(claims.values()), (
        f"{tag} is the pin under review and claims NO capability at all. That was "
        f"correct while the fork had published no flag table for it; "
        f"{contracts[-1].name} is one. A build we install and rip with should "
        f"have its capabilities derived from it."
    )
    for flag, claimed in claims.items():
        if not claimed:
            continue  # not claiming it is always honest
        assert f"`{flag}`" in published, (
            f"{tag} claims {flag} support, but {contracts[-1].name} — the newest "
            f"provider contract we hold — does not list it. A capability row must "
            f"be derived from their published table, never from ours."
        )


def test_the_durable_release_constant_is_still_a_capability_member() -> None:
    """The other side of the split, so it cannot be lost in the shuffle.

    ``FORK_RELEASE_4_COMMIT`` and ``PIN_UNDER_REVIEW`` were one constant until
    2026-08-21. Release 4 has a published flag table listing both flags, which is
    a permanent fact about that build; it must stay in both sets. If a rename ever
    drops it, a non-zero exit from that build silently downgrades to
    ``not_determined`` and the log-integrity check goes quiet on it.
    """
    tag = f"{fork_source.FORK_BRANCH}-g{fork_source.FORK_RELEASE_4_COMMIT}"
    assert tag in fork_source.BUILD_TAGS_ACCEPTING_VERIFY_LOG, tag
    assert tag in fork_source.BUILD_TAGS_ACCEPTING_CONSUMER_FLAG, tag
    assert fork_source.accepts_verify_log(tag) is True, tag
    assert fork_source.FORK_RELEASE_4_COMMIT != fork_source.PIN_UNDER_REVIEW, (
        "the two constants hold the same value, so the split that separated a "
        "durable capability fact from a per-round transient has been undone"
    )


@pytest.mark.parametrize("attribute", ["PIN_UNDER_REVIEW", "FORK_RELEASE_4_COMMIT"])
def test_both_constants_look_like_commits(attribute: str) -> None:
    """Cheap, and it catches the paste that lands a whole banner in a pin field."""
    value = getattr(fork_source, attribute)
    assert re.fullmatch(r"[0-9a-f]{7,40}", value), (
        f"{attribute} is {value!r}, which is not a bare commit hash. The build "
        f"tags below are composed as f'{{FORK_BRANCH}}-g{{{attribute}}}', so "
        f"anything else silently produces a tag no build prints."
    )


def test_the_under_review_pin_and_version_are_one_pairing_from_one_lap() -> None:
    """**The relation, which no test of either constant alone can express.**

    `PIN_UNDER_REVIEW` had a checker (above). `UNDER_REVIEW_TARGET.version` had
    none, so on 2026-09-01 the pin rolled to `978f9b0` while the version beside it
    still read `0.9.4-rc2+platterpus.10` — round 14's. Every field was individually
    defensible and the pairing named a build that has never existed, which is the
    2026-08-18 mis-pairing shape exactly: *the channel head's version rendered
    against the installed commit, every field true, the sentence false.*

    It is not cosmetic. That version string is what `--install-ripper` and the
    setup wizard label the build they compile, and what the handshake skeleton
    puts in `HANDSHAKE-RIPPER-VERSION` beside `HANDSHAKE-PIN` — so the seam would
    have carried a banner-and-pin combination no binary prints.

    Both halves are derived from the SAME inbound lap here, because reading them
    from two places is how they came apart. When a published manifest is the source
    (see the module docstring), both come from ONE of its entries, for the same reason.
    """
    source = _under_review_source()
    target = fork_source.UNDER_REVIEW_TARGET
    if source.lap is None:
        assert source.version is not None
        assert target.pin.casefold() == source.pin.casefold(), (
            f"UNDER_REVIEW_TARGET.pin is {target.pin!r} but {source.manifest} "
            f"publishes {source.pin!r}"
        )
        assert target.version == source.version, (
            f"UNDER_REVIEW_TARGET.version is {target.version!r} but {source.manifest} "
            f"pairs {source.pin} with {source.version!r}. The two fields name ONE "
            "build; a version rendered against a different commit is the "
            "mis-pairing this test exists to refuse."
        )
        return
    if source.under_test_number is not None:
        # Round 45's (A): the lap names the build under test in its pin policy,
        # and its banner names the approved pin, so the pairing is the policy's
        # commit with its `+platterpus.N`.
        assert target.pin.casefold() == source.pin.casefold(), (
            f"UNDER_REVIEW_TARGET.pin is {target.pin!r} but {source.lap} names "
            f"{source.pin!r} the build under test"
        )
        assert target.version.endswith(f"+platterpus.{source.under_test_number}"), (
            f"UNDER_REVIEW_TARGET.version is {target.version!r} but {source.lap} "
            f"names `.{source.under_test_number}` the build under test"
        )
        return
    newest = source.lap
    text = newest.read_text(encoding="utf-8")

    pin_match = _PIN_LINE.search(text)
    assert pin_match is not None
    declared_pin = pin_match.group(1)

    # `HANDSHAKE-RIPPER-VERSION: cyanrip <version> (<build tag>)` — the pairing as
    # THEY state it, which is the artifact this project treats as authoritative.
    banner = re.search(
        r"^HANDSHAKE-RIPPER-VERSION:[ \t]*cyanrip[ \t]+(?P<version>\S+)"
        r"[ \t]*\((?P<tag>[^)]+)\)",
        text,
        re.MULTILINE,
    )
    assert banner is not None, (
        f"{newest.name} declares no parseable HANDSHAKE-RIPPER-VERSION, so this "
        f"check has nothing to derive the pairing from"
    )

    assert target.pin.casefold() == declared_pin.casefold(), (
        f"UNDER_REVIEW_TARGET.pin is {target.pin!r} but {newest.name} declares "
        f"{declared_pin!r}"
    )
    assert target.version == banner.group("version"), (
        f"UNDER_REVIEW_TARGET.version is {target.version!r} but {newest.name} "
        f"declares {banner.group('version')!r} for that same pin. The two fields "
        f"name ONE build; a version rendered against a different commit is the "
        f"mis-pairing this test exists to refuse."
    )
    # And the tag they print must be one WE COMPOSE, or the acceptance run's
    # `expect-ripper-under-test` compares against a string no build emits.
    #
    # **EITHER THE REVIEWED PIN OR THE TEST PIN, and that widening is round 16's.**
    # This required the reviewed pin alone until 2026-09-07. Their laps 1 and 2
    # paired the banner with `ga9aedf0`; their lap 4 moved it to `gddc1e8c`, the
    # test pin — deliberately, because that is the build the joint session
    # installs, and `git diff a9aedf0..ddc1e8c -- src/ meson.build` is empty, so
    # the version string `0.9.4-rc2+platterpus.11` is correct for both and no
    # build is misnamed.
    #
    # A test pin is a SECOND legitimate answer to "which build does the round's
    # banner name", exactly as it was for `expect-ripper-under-test` — the same
    # widening, in a second place, from the same cause. `docs/testing.md` §5.o:
    # enforce a rule across the codebase, not at the place it was learned.
    #
    # The mis-pairing refusal is intact: the tag must be one of the two the round
    # actually names. Anything else is still the 2026-09-01 defect this test was
    # written for.
    printed = banner.group("tag").strip()
    accepted = {
        f"{fork_source.FORK_BRANCH}-g{target.pin}": "the reviewed pin",
        f"{fork_source.FORK_BRANCH}-g{fork_source.FORK_TEST_PIN}": "the test pin",
    }
    assert printed in accepted, (
        f"{newest.name} prints build tag {printed!r}, which is neither the "
        f"reviewed pin's ({fork_source.FORK_BRANCH}-g{target.pin}) nor the test "
        f"pin's ({fork_source.FORK_BRANCH}-g{fork_source.FORK_TEST_PIN}). A "
        f"version rendered against a third commit is the mis-pairing this test "
        f"exists to refuse"
    )
    # Non-vacuity: while a round is open with a test pin, the two are genuinely
    # different, so `printed in accepted` is a real choice rather than a set of
    # one. Between rounds they coincide and that is a legitimate state.
    assert len(accepted) == 2 or target.pin == fork_source.FORK_TEST_PIN, (
        "the reviewed pin and the test pin composed the same tag, so this check "
        "cannot tell the widening from the original — legitimate between rounds, "
        "but if a round is open the test-pin case has been lost"
    )


def test_the_PRODUCTION_pin_and_version_are_one_pairing_too() -> None:
    """The sibling of the test above, and it did not exist until the same defect
    arrived on the other pair.

    **`docs/testing.md` §5.o, measured.** On 2026-09-01 `UNDER_REVIEW_TARGET`'s pin
    and version came apart and the test above was written for it. On **2026-09-06**
    the *production* pair came apart in precisely the same way and nothing noticed:
    `FORK_PIN` rolled to `978f9b0` on the round-15 close, `FORK_EXPECTED_BUILD_TAG`
    followed because it is **derived** from the pin, and `FORK_EXPECTED_VERSION` —
    a hand-maintained literal — stayed at round 14's `0.9.4-rc2+platterpus.10`. The
    assembled `FORK_EXPECTED_BANNER` then read
    `cyanrip 0.9.4-rc2+platterpus.10 (platterpus-fork-g978f9b0)`: a version and a
    build tag no binary has ever printed together, with the whole suite green.

    **Not cosmetic.** That banner is `handshake_approval`'s `approved_banner` and
    the *"Approved pair: …"* sentence it renders into every rip report and
    EAC-compatible log, plus a user-facing line in the update dialog. The verdict
    itself keys on the build tag, so no rip is mis-graded — but the archival record
    would state a pairing that never existed, which this project treats as a defect
    in kind.

    Found by comparing the handshake skeleton's emitted `HANDSHAKE-RIPPER-VERSION`
    against the fork's own lap instead of pasting it — the seam would otherwise have
    carried the false pairing to them.

    Derived from the newest **CLOSED** round, because that is what approves a
    production pin; the sibling above derives from the newest lap declaring a pin,
    which is the right key for a build still under review.
    """
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    import handshake as _handshake

    closed = {
        int(line.split(":", 1)[0].removeprefix("round-"))
        for line in _handshake.round_status()
        if line.startswith("round-") and line.rstrip().endswith("CLOSED")
    }
    assert closed, "no round is CLOSED, so nothing approves the production pin"

    # The newest lap of a CLOSED round that declares FORK_PIN — that lap is the
    # approval, and its wire header states the pairing as THEY print it.
    approving = [
        path
        for path in _inbound_rounds()
        if (match := _PIN_LINE.search(path.read_text(encoding="utf-8")))
        and match.group(1).casefold() == fork_source.FORK_PIN.casefold()
        and _round_of(path) in closed
    ]
    assert approving, (
        f"no lap of a CLOSED round declares HANDSHAKE-PIN: {fork_source.FORK_PIN} — "
        "either the production pin was rolled to a build no closed round approved, "
        "or the roll happened without the record catching up"
    )

    newest = approving[-1]
    banner = re.search(
        r"^HANDSHAKE-RIPPER-VERSION:[ \t]*cyanrip[ \t]+(?P<version>\S+)"
        r"[ \t]*\((?P<tag>[^)]+)\)",
        newest.read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    assert banner is not None, (
        f"{newest.name} declares no parseable HANDSHAKE-RIPPER-VERSION, so this "
        "check has nothing to derive the pairing from"
    )

    assert fork_source.FORK_EXPECTED_VERSION == banner.group("version"), (
        f"FORK_EXPECTED_VERSION is {fork_source.FORK_EXPECTED_VERSION!r} but "
        f"{newest.name} declares {banner.group('version')!r} for pin "
        f"{fork_source.FORK_PIN}. FORK_EXPECTED_BUILD_TAG is DERIVED from the pin "
        "and this is a literal, so a roll moves one and not the other — which is "
        "how the banner came to name a build that never existed."
    )
    assert banner.group("tag").strip() == fork_source.FORK_EXPECTED_BUILD_TAG, (
        f"we compose {fork_source.FORK_EXPECTED_BUILD_TAG!r}; they print "
        f"{banner.group('tag').strip()!r}"
    )
    # THE ASSEMBLED VALUE, not just its parts. The two assertions above can both
    # hold while the f-string that joins them is wrong, and the assembled banner is
    # what reaches the rip report.
    assert fork_source.FORK_EXPECTED_BANNER == (
        f"cyanrip {banner.group('version')} ({banner.group('tag').strip()})"
    ), (
        f"FORK_EXPECTED_BANNER is {fork_source.FORK_EXPECTED_BANNER!r}, which is "
        f"not the line {newest.name} says that build prints"
    )
