"""`--prefer-accuraterip-match` (the fork's `.27`): sent only to a build that lists it.

The fork built the option in `.27` (`6e2ca21`; their round 36 lap 7 S3, which our
round 36 lap 3 S4 accepted): at the `-Z` repeat limit it keeps first a read
AccurateRip matches, at confidence 1 or more, the higher winning
(`cyanrip@709337a:src/cyanrip_main.c:1809-1834`).

**`.27` is released (2026-10-26, `5aeefc4`, their round 36 lap 10 S4)** and P1 of its
filed contract lists the option
(`round-36-lap-10-provider-contract-g580c46c.md:61`), so its tag,
`platterpus-fork-g5aeefc4`, joined the set. **`.28` joined on 2026-11-03** (`3f288fb`,
their round 37 lap 4 S2), P1 of ITS filed contract listing the option
(`round-37-lap-04-provider-contract-gef413b1.md:61`). **`.29` joined on 2026-11-04**
(`8d2ca72`, their round 38 lap 5 S5), P1 of ITS filed contract listing the option
(`round-38-lap-05-provider-contract-g2a06e064.md:61`). **`.30` joined on 2026-11-05**
(`5cc1c6b`, their round 38 lap 12 S4), P1 of ITS filed contract listing the option
(`round-38-lap-12-provider-contract-g0c276fc.md:61`). **`.31` joined on 2026-11-11**
(`e531a33`, their round 39 lap 1 S2), P1 of ITS filed contract listing the option
(`round-39-lap-01-provider-contract-g6eacb8b.md:61`). **`.32` joined on 2026-11-13**
(`edb73dd`, their round 40 lap 1 S2), P1 of ITS filed contract listing the option
(`round-40-lap-01-provider-contract-gbfe2766.md:61`). **`.33` joined on 2026-11-16**
(`13bec0a`, their round 41 lap 1 S2), P1 of ITS filed contract listing the option
(`round-41-lap-01-provider-contract-g965ca8b.md:61`). **`.34` joined on 2026-11-16**
(`fb28088`, their round 41 lap 3 S9, accepted on our owner's word that day), P1 of
ITS filed contract listing the option
(`round-41-lap-03-provider-contract-g3069c11.md:61`). **`.35` joined on 2026-11-23**
(`1280aa4`, their round 42 lap 1), P1 of ITS filed contract listing the option
(`round-42-lap-01-provider-contract-g11c2d91.md:61`). **`.36` joined on 2026-11-30**
(`ed95bf2`, round 44's subject), P1 of ITS filed contract listing the option
(`round-43-lap-05-provider-contract-g93422c9.md:61`). **`.37` joined on 2026-12-03**
(`a815ed3`, round 44's closing pin), P1 of ITS filed contract listing the option
(`round-44-lap-05-provider-contract-g01fbb78.md:61`). cyanrip refuses an option it
does not know, and every availability probe reads a refused run as a missing ripper,
so the gate is the whole safety of the flag: these tests hold that `.27` to `.37`
get it on every rip and that no other build does, including `.26`,
`.25` and the fork's unreleased lap-7 build of the same option.
"""

from __future__ import annotations

import pytest

from platterpus.adapters.cyanrip_backend import (
    PREFER_ACCURATERIP_MATCH_FLAG,
    CyanripImpl,
    prefer_accuraterip_match_args_for_build,
)
from platterpus.deps import fork_source

#: `.27`'s build tag: `meson.build` line 21 at `5aeefc4` declares
#: `0.9.4-rc3+platterpus.27`, and their lap 10's RIPPER-VERSION names
#: `platterpus-fork-g5aeefc4`.
_TAG_27 = "platterpus-fork-g5aeefc4"

#: `.28`'s build tag: `meson.build` line 21 at `3f288fb` declares
#: `0.9.4-rc3+platterpus.28`, and their round 37 lap 4's RIPPER-VERSION names
#: `platterpus-fork-g3f288fb`.
_TAG_28 = "platterpus-fork-g3f288fb"

#: `.29`'s build tag: `meson.build` line 21 at `8d2ca72` declares
#: `0.9.4-rc3+platterpus.29`, and their round 38 lap 5's RIPPER-VERSION names
#: `platterpus-fork-g8d2ca72`.
_TAG_29 = "platterpus-fork-g8d2ca72"

#: `.30`'s build tag: `meson.build` line 21 at `5cc1c6b` declares
#: `0.9.4-rc3+platterpus.30`, and their round 38 lap 12's RIPPER-VERSION names
#: `platterpus-fork-g5cc1c6b`.
_TAG_30 = "platterpus-fork-g5cc1c6b"

#: `.31`'s build tag: `meson.build` line 21 at `e531a33` declares
#: `0.9.4-rc3+platterpus.31`, and their round 39 lap 1's RIPPER-VERSION names
#: `platterpus-fork-ge531a33`.
_TAG_31 = "platterpus-fork-ge531a33"

#: `.32`'s build tag: `meson.build` line 21 at `edb73dd` declares
#: `0.9.4-rc3+platterpus.32`, and their round 40 lap 1's RIPPER-VERSION names
#: `platterpus-fork-gedb73dd`.
_TAG_32 = "platterpus-fork-gedb73dd"

#: `.33`'s build tag: `meson.build` line 21 at `13bec0a` declares
#: `0.9.4-rc3+platterpus.33`, and their round 41 lap 1's RIPPER-VERSION names
#: `platterpus-fork-g13bec0a`.
_TAG_33 = "platterpus-fork-g13bec0a"

#: `.34`'s build tag: `meson.build` line 21 at `fb28088` declares
#: `0.9.4-rc3+platterpus.34`, and their round 41 lap 3's RIPPER-VERSION names
#: `platterpus-fork-gfb28088`.
_TAG_34 = "platterpus-fork-gfb28088"

#: `.35`'s build tag: `meson.build` line 21 at `1280aa4` declares
#: `0.9.4-rc3+platterpus.35`, and their round 42 lap 1's RIPPER-VERSION names
#: `platterpus-fork-g1280aa4`.
_TAG_35 = "platterpus-fork-g1280aa4"
#: `.36`'s build tag: `meson.build` line 21 at `ed95bf2` declares
#: `0.9.4-rc3+platterpus.36`, published on beta at `release_seq` 51.
_TAG_36 = "platterpus-fork-ged95bf2"
#: `.37`'s build tag: `meson.build` line 21 at `a815ed3` declares
#: `0.9.4-rc3+platterpus.37`, published on beta at `release_seq` 52.
_TAG_37 = "platterpus-fork-ga815ed3"
#: `.38`'s build tag: round 45's build under test from 2026-12-09, not
#: published; `meson.build` line 21 at `6366c078` declares
#: `0.9.4-rc3+platterpus.38`, and its contract (`round-45-lap-09-provider-contract-g43349d5.md`)
#: lists the option at P1 line 62.
_TAG_38 = "platterpus-fork-g6366c07"
#: `.39` rebuilt's build tag: round 46's build under review from 2026-12-16, not
#: published; `meson.build` line 21 at `b01dfff0` declares
#: `0.9.4-rc3+platterpus.39`, and its contract (`round-46-lap-03-provider-contract-g8e710b4.md`)
#: lists the option at P1 line 62.
_TAG_39 = "platterpus-fork-gb01dfff"
#: `.40`'s build tag: round 47's build under review and on beta from 2026-12-23;
#: `meson.build` line 21 at `9559c6fd` declares `0.9.4-rc3+platterpus.40`, and its
#: contract (`round-47-lap-01-provider-contract-g4a7b8a6.md`) lists the option at P1 line 62.
_TAG_40 = "platterpus-fork-g9559c6f"
#: `.41`, round 48's build, approved by it, and `FORK_PIN` from its close;
#: its contract (`round-48-lap-01-provider-contract-gb5be292.md`) lists the option at P1 line 62.
_TAG_41 = "platterpus-fork-g178ed48"
#: `.42`, round 49's build under review, released after round 48 closed;
#: its contract (`round-48-lap-09-provider-contract-g153d790.md`) lists the option at P1 line 62.
_TAG_42 = "platterpus-fork-g132256a"

#: The fork's lap-7 build (`platterpus-fork-g709337a`), which carries the option and
#: was never released. Unlisted: a build joins on its own filed contract, not on
#: having the code.
_TAG_27_UNRELEASED_BUILD = "platterpus-fork-g709337a"


def _argv(tag: str, **options: object) -> list[str]:
    return CyanripImpl(binary_path="cyanrip")._build_rip_argv(
        "/dev/sr0",
        unknown=False,
        cover_art="embed",
        max_retries=5,
        read_offset_override=667,
        ripper_build_tag=tag,
        **options,  # type: ignore[arg-type]  # keyword options of the builder, typed there
    )


@pytest.fixture(
    params=[
        _TAG_27,
        _TAG_28,
        _TAG_29,
        _TAG_30,
        _TAG_31,
        _TAG_32,
        _TAG_33,
        _TAG_34,
        _TAG_35,
        _TAG_36,
        _TAG_37,
        _TAG_38,
        _TAG_39,
        _TAG_40,
        _TAG_41,
        _TAG_42,
    ],
    ids=[
        ".27",
        ".28",
        ".29",
        ".30",
        ".31",
        ".32",
        ".33",
        ".34",
        ".35",
        ".36",
        ".37",
        ".38",
        ".39",
        ".40",
        ".41",
        ".42",
    ],
)
def listed(request: pytest.FixtureRequest) -> str:
    """Each listed tag, asserted to be in the real set, not patched in."""
    tag: str = request.param
    assert tag in fork_source.BUILD_TAGS_ACCEPTING_PREFER_ACCURATERIP_MATCH
    return tag


# --- today: `.27` to `.40` accept it --------------------------------------------------


def test_only_27_to_42_are_listed() -> None:
    assert fork_source.BUILD_TAGS_ACCEPTING_PREFER_ACCURATERIP_MATCH == frozenset(
        {
            _TAG_27,
            _TAG_28,
            _TAG_29,
            _TAG_30,
            _TAG_31,
            _TAG_32,
            _TAG_33,
            _TAG_34,
            _TAG_35,
            _TAG_36,
            _TAG_37,
            _TAG_38,
            _TAG_39,
            _TAG_40,
            _TAG_41,
            _TAG_42,
        }
    )
    # Non-triviality: the production pin IS `.37` from round 44's close
    # (2026-12-07), which was also the build under review, so a rig on it sends
    # the flag; `.35`, the pin before it (round 42, approved again by round 43),
    # `.36`, under review for round 44 before `.37`, `.34`, `.33`, under review
    # before `.34`, `.27`, `.28`, `.30`, `.31` and `.32`, the pins before those,
    # and `.29`, under review before `.30`, still run on rigs that installed them
    # and still take the flag.
    # `.40` is FORK_PIN from round 47's close (2026-12-26), and was its build under
    # review from 2026-12-23; `.39`, the pin before it, still runs on rigs 0.7.140
    # to 0.7.142 installed, `.38` on 0.7.137 to 0.7.139, and `.37` on 0.7.134 to
    # 0.7.136: all three keep the flag.
    assert f"{fork_source.FORK_BRANCH}-g{fork_source.FORK_PIN}" == _TAG_41
    assert f"{fork_source.FORK_BRANCH}-g{fork_source.PIN_UNDER_REVIEW}" == _TAG_42
    assert fork_source.accepts_prefer_accuraterip_match(_TAG_35)
    assert fork_source.accepts_prefer_accuraterip_match(_TAG_36)
    assert fork_source.accepts_prefer_accuraterip_match(_TAG_34)
    assert fork_source.accepts_prefer_accuraterip_match(_TAG_33)
    assert fork_source.accepts_prefer_accuraterip_match(_TAG_32)
    assert fork_source.accepts_prefer_accuraterip_match(_TAG_27)
    assert fork_source.accepts_prefer_accuraterip_match(_TAG_28)
    assert fork_source.accepts_prefer_accuraterip_match(_TAG_29)
    assert fork_source.accepts_prefer_accuraterip_match(_TAG_30)
    assert fork_source.accepts_prefer_accuraterip_match(_TAG_31)


def test_no_other_build_is_sent_it() -> None:
    for tag in (
        # `.25`, named by its commit: until round 36 closed it was FORK_PIN, and
        # `.27`, which takes the flag, is FORK_PIN from 2026-10-28.
        "platterpus-fork-g5f1d036",
        "platterpus-fork-gca0f097",  # `.26`
        _TAG_27_UNRELEASED_BUILD,
        "release",  # stock cyanrip
        "",
    ):
        assert not fork_source.accepts_prefer_accuraterip_match(tag), tag
        assert PREFER_ACCURATERIP_MATCH_FLAG not in _argv(tag), tag


def test_the_flag_is_spelled_as_27s_p1_spells_it() -> None:
    """`round-36-lap-10-provider-contract-g580c46c.md:61`:
    `| none | `--prefer-accuraterip-match` |`."""
    assert PREFER_ACCURATERIP_MATCH_FLAG == "--prefer-accuraterip-match"


def test_a_filed_contract_listing_the_option_forces_the_question() -> None:
    """The tripwire for the set's one obligation: when a filed provider contract's P1
    lists the option, that build is released, and the set must have been asked about
    it. The newest filed contract is `.27`'s, which lists it, so the branch below is
    taken (asserted, so the tripwire cannot pass by finding nothing)."""
    from test_argv_surface_agreement import contract_flags, newest_provider_contract

    # Through `contract_flags`, so `.37`'s contract, the newest, is read from its
    # PROVIDER-CONTRACT.json (our round 44 lap 2 S15), an older one from its table.
    published = contract_flags(newest_provider_contract())
    assert "--prefer-disc-isrc" in published  # floor: P1 was read
    assert PREFER_ACCURATERIP_MATCH_FLAG in published
    assert fork_source.BUILD_TAGS_ACCEPTING_PREFER_ACCURATERIP_MATCH, (
        "the newest filed provider contract lists --prefer-accuraterip-match in "
        "P1 and no build tag is in BUILD_TAGS_ACCEPTING_PREFER_ACCURATERIP_MATCH; "
        "add the released build's tag (fork_source.py says how)"
    )


# --- the listed build ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("suffix", "other", "sent"),
    [("", "", True), ("-dirty", "", True), ("", "platterpus-fork-gca0f097", False)],
)
def test_the_option_goes_only_to_a_listed_tag(
    listed: str, suffix: str, other: str, sent: bool
) -> None:
    tag = other or f"{listed}{suffix}"
    assert fork_source.accepts_prefer_accuraterip_match(tag) is sent
    assert prefer_accuraterip_match_args_for_build(tag) == (
        [PREFER_ACCURATERIP_MATCH_FLAG] if sent else []
    )


@pytest.mark.parametrize(
    "options",
    [{}, {"secure_rerip_matches": 2}, {"prefer_disc_isrc": True}],
    ids=["plain", "with -Z", "with --prefer-disc-isrc"],
)
def test_every_rip_to_a_listed_build_sends_it_once(
    listed: str, options: dict[str, object]
) -> None:
    """No setting: it acts only at the `-Z` limit, so it goes on every rip."""
    argv = _argv(listed, **options)
    assert argv.count(PREFER_ACCURATERIP_MATCH_FLAG) == 1
    assert PREFER_ACCURATERIP_MATCH_FLAG not in _argv("", **options)


def test_the_generated_contract_publishes_it_for_the_listed_build(
    listed: str,
) -> None:
    """The input half of the seam is derived from a real call to the builder, so
    the listed build's flag reaches §3 and `tests/test_argv_surface_agreement.py`
    without anyone editing a doc."""
    argv = _argv(listed, secure_rerip_matches=2)
    assert PREFER_ACCURATERIP_MATCH_FLAG in argv
    assert "-N" in argv  # the metadata-lookup guard still holds beside it
