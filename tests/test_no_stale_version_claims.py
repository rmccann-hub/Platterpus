"""Catch a doc that *claims* a version it is no longer on.

The doc-stamp convention (`test_doc_version_stamps.py`) tracks **when a doc was
last edited**. It does not track whether the doc's *prose* makes a claim about
the current version — and those are different things. A doc nobody has touched
since v0.5.0 legitimately keeps a v0.5.0 stamp; that is the convention working.
But a doc that *says* "Status: v0.5.x — public pre-release" is making an
assertion about the present, and that assertion expires whether or not anyone
edits the file.

That is exactly how it slipped: the README still announced v0.5.x through the
whole v0.6.0 cycle, past a release, and the stamp gate had nothing to say
because the stamp was accurate. The maintainer caught it by reading the front
page — and noted it *"has happened many times"*, which is the real finding: a
convention that keeps failing is not a convention, it is a wish.

So this file is the gate in **both** directions:

* **§1 — no doc may claim a version older than the current one** (the bug
  above), and
* **§4 — the front page's FACTS, not merely its version number**: the exact
  version in its status banner, and whether it asserts a handshake round is open.
  Added 2026-08-27 after the README was found stale with every existing gate
  green. (Its pin and round gates were deleted on 2026-10-07, when the docs
  stopped copying the pin and round; the §4 note says why.)
* **§2 — bumping `__version__` forces the release-facing docs to follow.** The
  CHANGELOG must have a section and a compare link for the new version; the
  README's status banner and SECURITY.md's supported-versions line must name
  its minor. Miss any of them and the release goes red, before it ships rather
  than after someone reads the front page.

**Scope, deliberately narrow.** Only *user-facing* docs, and only patterns that
read as a claim about the current release — "Status: vX.Y", "latest released
`vX.Y.x` is supported". Historical prose ("this was the v0.5.8 crash", "New in
v0.5.0") is legitimate and common, so it is not matched: a check that fired on
every mention of an old version would be turned off within a week.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from platterpus import __version__

_REPO_ROOT = Path(__file__).resolve().parent.parent

#: Docs a user or a would-be reporter reads to learn what the project *is* now.
#: Not CHANGELOG/session-log/PLANNING — those are records of the past, where an
#: old version number is the whole point.
USER_FACING_DOCS: tuple[str, ...] = ("README.md", "SECURITY.md")

#: The README's status banner, `**Status: vX.Y.Z — …`. ONE object, used by every
#: test that reads the banner: the minor-level sweep below (through
#: `_CLAIM_PATTERNS`), its floor, the exact-version sweep and that sweep's
#: non-triviality check. Until 2026-09-25 the exact-version sweep and its
#: non-triviality test each carried their own literal copy, so the floor
#: (`test_the_patterns_actually_match_something`) certified a regex the exact
#: sweep did not use — a floor under a different building.
#: A pre-release suffix (`0.6.66b1`) is part of the version: without it, a beta's
#: banner read as the final release it precedes (2026-10-06, the first beta since
#: 0.6.12), so the exact-version sweep compared `0.6.66` with `0.6.66b1`.
_STATUS_BANNER: re.Pattern[str] = re.compile(
    r"\*\*Status:\s*v(?P<ver>\d{1,3}(?:\.\d{1,3}){0,2}(?:(?:a|b|rc)\d+)?)",
    re.IGNORECASE,
)

#: Patterns that assert something about the CURRENT release. Each captures the
#: version it claims. Bounded quantifiers per the project rule.
_CLAIM_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("status banner", _STATUS_BANNER),
    (
        "supported-versions statement",
        re.compile(
            r"latest released\s*`?v(?P<ver>\d{1,3}(?:\.\d{1,3}){0,2})", re.IGNORECASE
        ),
    ),
)


def _current_minor() -> tuple[int, int]:
    parts = __version__.split(".")
    return int(parts[0]), int(parts[1])


def _claimed_minor(text: str) -> tuple[int, int] | None:
    """(major, minor) from a claim like `0.5.x` / `0.6` / `0.6.1`."""
    bits = [b for b in text.split(".") if b.isdigit()]
    if len(bits) < 2:
        return None
    return int(bits[0]), int(bits[1])


@pytest.mark.parametrize("doc", USER_FACING_DOCS)
def test_no_user_facing_doc_claims_an_old_version(doc: str) -> None:
    """A "Status: vX.Y" that has fallen behind `__version__` is a lie on the
    front page, and the stamp gate cannot see it."""
    path = _REPO_ROOT / doc
    assert path.exists(), f"{doc} is missing"
    text = path.read_text(encoding="utf-8")
    current = _current_minor()

    stale: list[str] = []
    for label, pattern in _CLAIM_PATTERNS:
        for match in pattern.finditer(text):
            claimed = _claimed_minor(match.group("ver"))
            if claimed is not None and claimed < current:
                stale.append(
                    f"{doc}: {label} claims v{match.group('ver')} but "
                    f"__version__ is {__version__}"
                )
    assert not stale, "; ".join(stale)


def test_the_patterns_actually_match_something() -> None:
    """A floor, and the one this check most needs.

    "No stale claims found" is satisfied perfectly by patterns that match
    nothing at all — which is what a reworded README would silently produce. So
    require that each pattern still finds its claim *somewhere* in the docs it
    polices.
    """
    corpus = "\n".join(
        (_REPO_ROOT / doc).read_text(encoding="utf-8") for doc in USER_FACING_DOCS
    )
    for label, pattern in _CLAIM_PATTERNS:
        assert pattern.search(corpus), (
            f"the '{label}' pattern matches nothing in {USER_FACING_DOCS} — "
            "either the wording changed (update the pattern) or the claim was "
            "removed (drop it). A pattern that cannot match cannot fail."
        )


def test_it_would_catch_the_bug_that_prompted_it() -> None:
    """Revert-proof, without editing the repo: feed the checker the exact text
    the README carried through the whole v0.6.0 cycle and confirm it fires."""
    was = "> **Status: v0.5.x — public pre-release.** Implemented end-to-end..."
    current = _current_minor()
    hits = [
        _claimed_minor(m.group("ver"))
        for _, pattern in _CLAIM_PATTERNS
        for m in pattern.finditer(was)
    ]
    assert hits, "the status-banner pattern no longer matches the historical text"
    assert any(h is not None and h < current for h in hits)


def test_the_readme_documents_every_cli_flag() -> None:
    """Every terminal flag the app accepts should be findable by a user reading
    the README, or it may as well not exist.

    Derived from `app.py`'s source rather than a hand-kept list, so adding a
    flag forces a README edit in the same change. Read from the source rather
    than by importing the parser because it is built inside `main()`, and
    refactoring an entry point to suit a test is the wrong trade — the harness
    should adapt to the product.
    """
    source = (_REPO_ROOT / "src" / "platterpus" / "app.py").read_text(encoding="utf-8")
    readme = (_REPO_ROOT / "README.md").read_text(encoding="utf-8")

    flags = set(re.findall(r'add_argument\(\s*"(--[a-z][a-z0-9-]{1,30})"', source))
    assert len(flags) >= 5, f"only found {len(flags)} flags; the grep has drifted"

    # `--version` and `--uninstall` are documented by behaviour elsewhere in the
    # README; every diagnostic flag must appear verbatim.
    missing = sorted(f for f in flags if f not in readme)
    assert not missing, (
        f"CLI flags the README never mentions: {missing}. A flag a user cannot "
        "discover is a flag that does not exist for them."
    )


# --- §2: bumping the version forces the docs to follow -----------------------
#
# The recurring failure this file exists for. Each check below fails the moment
# `__version__` moves without its doc, so the version bump and the docs land in
# one change or not at all.

_CHANGELOG = _REPO_ROOT / "CHANGELOG.md"

#: The releases from 0.6.66 back to 0.0.1, moved word for word with their compare
#: links on 2026-12-20, when `CHANGELOG.md` reached 20,643 lines (TASKS R237). The
#: current-version checks read only `CHANGELOG.md`, where a release adds its
#: section. The link checks read both: the archive's links are still links a reader
#: follows, and its *Earlier versions* section is where the untagged versions are
#: named. A reference-style link resolves only inside the file that defines it, so
#: each file is checked against itself, never against the two joined.
_CHANGELOG_ARCHIVE = _REPO_ROOT / "docs" / "archive" / "changelog-to-0.6.66.md"

#: Each changelog file and the fewest link rows it must yield (FLOOR: a pattern
#: that stopped matching would pass every link check by sweeping an empty set). The
#: live file held 40 at the cut and grows by one a release; the archive holds 66
#: and is not maintained, so its floor is its whole count.
_CHANGELOG_LINK_FLOORS: dict[Path, int] = {_CHANGELOG: 35, _CHANGELOG_ARCHIVE: 66}


def _link_rows(path: Path) -> list[tuple[str, str]]:
    """``(label, url)`` for each reference-link row in one changelog file."""
    text = path.read_text(encoding="utf-8")
    rows: list[tuple[str, str]] = re.findall(
        r"^\[([^\]]+)\]:\s*(\S+)\s*$", text, re.MULTILINE
    )
    floor = _CHANGELOG_LINK_FLOORS[path]
    assert len(rows) >= floor, (
        f"only {len(rows)} link row(s) parsed from {path.name} (floor {floor}); "
        "the format changed or the pattern broke, and those are different findings"
    )
    return rows


def test_the_changelog_has_a_section_for_the_current_version() -> None:
    """A released version with no changelog section is a release nobody can
    read. `[Unreleased]` alone does not count — that is the *next* one."""
    text = _CHANGELOG.read_text(encoding="utf-8")
    heading = re.compile(rf"^##\s*\[{re.escape(__version__)}\]", re.MULTILINE)
    assert heading.search(text), (
        f"CHANGELOG.md has no '## [{__version__}]' section. Move the "
        "[Unreleased] entries under a dated heading before releasing."
    )


def test_the_changelog_has_a_compare_link_for_the_current_version() -> None:
    """The heading without the link renders as literal brackets on GitHub."""
    text = _CHANGELOG.read_text(encoding="utf-8")
    assert re.search(rf"^\[{re.escape(__version__)}\]:\s*http", text, re.MULTILINE), (
        f"CHANGELOG.md has no '[{__version__}]: https://…' compare link"
    )


def test_every_compare_link_POINTS_AT_THE_VERSION_IT_LABELS() -> None:
    """A link that exists is not a link that goes anywhere.

    **The check above asks whether a compare link is PRESENT and never where it
    goes** — *"can this check be satisfied by the wrong thing?"* — and on
    2026-09-06 it was. Restamping the docs with a blanket replace of `v0.6.39`
    turned `[0.6.40]: …/compare/v0.6.39...v0.6.40` into
    `…/compare/v0.6.40...v0.6.40`: a link from a version to itself, which GitHub
    renders as an **empty diff**, under a heading listing that release's changes.
    Every existing gate passed. Proved by the revert probe rather than assumed —
    reintroducing the bad link left the whole file green.

    The sweep also found one **pre-existing** row: `[0.2.0]` pointed at
    `v0.1.0...v0.2.1`, the line above it copied, so that entry had always linked to
    the next version's diff.

    **What this does NOT check:** whether the tags exist, which needs GitHub. The
    test below this one keeps out the versions measured to have none.
    """
    # FLOOR, per file, in `_link_rows`. A regex that stopped matching would make
    # this pass by sweeping an empty set, which is the shape this whole file is
    # written against. Was 100 until 2026-09-25, when the 85 rows for versions with
    # no tag on GitHub were removed (maintainer decision D7, TASKS.md), leaving 60;
    # 106 when the file was split on 2026-12-20, 40 kept and 66 archived.
    rows = [
        (f"{path.name} {label}", label, url)
        for path in _CHANGELOG_LINK_FLOORS
        for label, url in _link_rows(path)
    ]

    problems: list[str] = []
    compared = 0
    for where, label, url in rows:
        match = re.search(r"/compare/v?(?P<lo>.+?)\.\.\.v?(?P<hi>.+)$", url)
        if match is None:
            continue  # a /releases/tag/… row: nothing to compare
        compared += 1
        lo, hi = match.group("lo"), match.group("hi")
        if lo == hi:
            problems.append(f"{where} compares {lo} with itself — an empty diff")
        elif label == "Unreleased":
            if hi != "HEAD":
                problems.append(f"{where} must end at HEAD, ends at {hi}")
        elif hi != label:
            problems.append(f"{where} is labelled {label} but ends at {hi}")

    assert compared >= 100, (
        f"only {compared} compare link(s) examined; the URL shape changed"
    )
    assert not problems, "malformed compare links:\n  " + "\n  ".join(problems)


#: Versions with a CHANGELOG heading and no tag on GitHub, measured 2026-09-25
#: against the repository's tag list (59 tags, the oldest v0.6.4). Every version
#: below 0.6.4 is untagged as well; :func:`_has_no_tag` covers those by number.
_UNTAGGED_SINCE_064: frozenset[str] = frozenset(
    {f"0.6.4b{n}" for n in (*range(1, 12), 13, 14, 15)} | {"0.6.7", "0.6.27", "0.6.46"}
)


def _has_no_tag(version: str) -> bool:
    """True for a version measured to have no tag on GitHub."""
    if version in _UNTAGGED_SINCE_064:
        return True
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:b\d+)?", version)
    if match is None:
        return False
    return tuple(int(part) for part in match.groups()) < (0, 6, 4)


def test_no_link_names_a_version_that_has_no_tag() -> None:
    """A link to a tag that does not exist goes nowhere, however well it is labelled.

    Until 2026-09-25 the CHANGELOG carried 85 of them: every version below 0.6.4,
    and seventeen later ones. The maintainer decided (TASKS.md D7) to mark those
    versions as history and remove the links. This keeps them out, both as a
    link's own version and as the version it compares from.
    """
    rows = [
        (path.name, label, url)
        for path in _CHANGELOG_LINK_FLOORS
        for label, url in _link_rows(path)
    ]
    dead: list[str] = []
    for where, label, url in rows:
        named = [label]
        compare = re.search(r"/compare/v?(?P<lo>.+?)\.\.\.v?(?P<hi>.+)$", url)
        tag = re.search(r"/releases/tag/v?(?P<tag>.+)$", url)
        if compare is not None:
            named += [compare.group("lo"), compare.group("hi")]
        elif tag is not None:
            named.append(tag.group("tag"))
        dead += [f"{where} [{label}] names {v}" for v in named if _has_no_tag(v)]
    assert not dead, "links to versions with no tag on GitHub:\n  " + "\n  ".join(dead)


def test_the_untagged_check_fires_on_the_links_that_were_removed() -> None:
    assert _has_no_tag("0.6.3") and _has_no_tag("0.1.0") and _has_no_tag("0.5.16")
    assert _has_no_tag("0.6.46") and _has_no_tag("0.6.4b15")
    assert not _has_no_tag("0.6.4") and not _has_no_tag("0.6.12b1")
    assert not _has_no_tag("0.6.45") and not _has_no_tag("Unreleased")


def test_every_tagged_version_heading_still_has_its_link() -> None:
    """The other direction: removing dead links must not take live ones with them.

    Per file: a heading's link has to be defined in the file the heading is in.
    """
    tagged_seen = 0
    missing: list[str] = []
    for path in _CHANGELOG_LINK_FLOORS:
        text = path.read_text(encoding="utf-8")
        headings = re.findall(r"^## \[([^\]]+)\]", text, re.MULTILINE)
        linked = {label for label, _url in _link_rows(path)}
        tagged = [h for h in headings if h != "Unreleased" and not _has_no_tag(h)]
        tagged_seen += len(tagged)
        missing += [f"{path.name} [{h}]" for h in tagged if h not in linked]
    assert tagged_seen >= 100, f"only {tagged_seen} tagged heading(s) found"
    assert not missing, f"tagged versions whose heading has no link: {missing}"


def test_each_release_is_in_one_changelog_file_and_the_chain_crosses_the_cut() -> None:
    """The split of 2026-12-20 (TASKS R237) made two files; this keeps them one record.

    A version's section is in exactly one of them, and the oldest compare link
    left in `CHANGELOG.md` starts from the newest version in the archive, so the
    run of diffs a reader follows does not skip a release at the cut.
    """
    per_file = {
        path: re.findall(
            r"^## \[([^\]]+)\]", path.read_text(encoding="utf-8"), re.MULTILINE
        )
        for path in _CHANGELOG_LINK_FLOORS
    }
    live, archived = per_file[_CHANGELOG], per_file[_CHANGELOG_ARCHIVE]
    assert len(live) >= 35 and len(archived) >= 150, (len(live), len(archived))
    both = sorted(set(live) & set(archived))
    assert not both, f"versions with a section in both changelog files: {both}"
    oldest_live_url = dict(_link_rows(_CHANGELOG))[live[-1]]
    assert oldest_live_url.endswith(f"/compare/v{archived[0]}...v{live[-1]}"), (
        f"{_CHANGELOG.name}'s oldest release, {live[-1]}, links {oldest_live_url}; "
        f"its diff should start from the archive's newest, {archived[0]}"
    )


def test_the_unreleased_compare_link_points_at_the_current_version() -> None:
    """`compare/v0.6.0...HEAD` after releasing 0.6.1 shows the wrong diff —
    a stale link that looks entirely plausible."""
    text = _CHANGELOG.read_text(encoding="utf-8")
    match = re.search(
        r"^\[Unreleased\]:\s*\S*compare/v(?P<ver>\S+?)\.\.\.HEAD", text, re.MULTILINE
    )
    assert match, "CHANGELOG.md has no [Unreleased] compare link"
    assert match.group("ver") == __version__, (
        f"[Unreleased] compares against v{match.group('ver')} but the current "
        f"version is {__version__}"
    )


#: The AppStream file the AppImage carries into software centres (TASKS R395).
_APPSTREAM = (
    _REPO_ROOT
    / "build"
    / "python-appimage"
    / "io.github.rmccann_hub.Platterpus.appdata.xml"
)


def test_the_appstream_file_names_the_current_release() -> None:
    """A software centre shows the version and date of the first ``<release>``
    in the AppImage's AppStream file, so a release that did not add its own line
    would be listed under the previous one's number. The date is the
    CHANGELOG heading's, read from it rather than typed twice."""
    text = _APPSTREAM.read_text(encoding="utf-8")
    first = re.search(r'<release version="(?P<ver>[^"]+)" date="(?P<date>[^"]+)"', text)
    assert first is not None, f"{_APPSTREAM.name} carries no <release> line"
    assert first.group("ver") == __version__, (
        f"{_APPSTREAM.name}'s newest release is {first.group('ver')}, and this is "
        f'{__version__}: add <release version="{__version__}" date="…"/> as the '
        "first line of its <releases>, dated as the CHANGELOG heading"
    )
    heading = re.search(
        rf"^## \[{re.escape(__version__)}\] — (?P<date>\d{{4}}-\d{{2}}-\d{{2}})",
        _CHANGELOG.read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    assert heading is not None, f"CHANGELOG.md has no dated [{__version__}] heading"
    assert first.group("date") == heading.group("date"), (
        f"{_APPSTREAM.name} dates {__version__} {first.group('date')}; the "
        f"CHANGELOG dates it {heading.group('date')}"
    )


@pytest.mark.parametrize("doc", USER_FACING_DOCS)
def test_each_release_facing_doc_names_the_current_minor(doc: str) -> None:
    """The positive form of §1: not merely "nothing stale", but "the current
    minor is actually stated". A README whose status banner was deleted would
    satisfy the negative check and tell the reader nothing.
    """
    text = (_REPO_ROOT / doc).read_text(encoding="utf-8")
    major, minor = _current_minor()
    assert re.search(rf"v{major}\.{minor}\b", text), (
        f"{doc} never mentions the current minor (v{major}.{minor}). Its "
        "version claim was removed or has fallen behind."
    )


def test_the_release_facing_docs_are_stamped_current() -> None:
    """These specific docs must carry the current stamp at release time,
    whether or not their body changed — they are the ones a user reads to learn
    what the project is *now*, so an old stamp on them reads as neglect even
    when it is technically accurate."""
    footer = re.compile(r"^\*Last updated for Platterpus v(\S+?)\.\*$", re.MULTILINE)
    stale = []
    for doc in USER_FACING_DOCS:
        found = footer.findall((_REPO_ROOT / doc).read_text(encoding="utf-8"))
        if not found:
            stale.append(f"{doc} (no footer)")
        elif found[0] != __version__:
            stale.append(f"{doc} (stamped v{found[0]})")
    assert not stale, (
        f"release-facing docs not stamped v{__version__}: {', '.join(stale)}"
    )


#: The line in the parity record that names the release it was last checked for.
_PARITY_CHECKED: re.Pattern[str] = re.compile(
    r"^\*\*Checked for release (\d+\.\d+\.\d+)\.\*\*", re.MULTILINE
)


def test_the_parity_record_was_checked_for_this_release() -> None:
    """**Every release re-checks the EAC parity record** (the owner, 2026-12-16:
    *"make sure parity data on both sides is updated as a rule on new
    releases"*; TASKS R364). A footer stamp says when a doc was edited, which a
    release can skip; this line says which release the parity record was READ
    FOR, so a version bump is refused until someone has re-checked Part H.7
    against `TASKS.md` and moved the line (`docs/architecture.md` §6.5, release
    step 3). Between releases the line names the current one and passes."""
    text = (_REPO_ROOT / "docs" / "eac-parity.md").read_text(encoding="utf-8")
    found = _PARITY_CHECKED.findall(text)
    assert len(found) == 1, (
        f"docs/eac-parity.md must carry one '**Checked for release X.Y.Z.**' line; "
        f"found {found}"
    )
    assert found[0] == __version__, (
        f"docs/eac-parity.md was last checked for {found[0]}, and this is "
        f"{__version__}: re-check the parity record (Part H.7 against TASKS.md, "
        "and any F3 grade this release changes), then move the line"
    )


def test_the_roadmap_was_checked_for_this_release() -> None:
    """The roadmap is parity data too (the owner, 2026-12-16: *"did this also
    update all related parity files and such, like the roadmap?"*; TASKS R364):
    `TASKS.md`'s roadmap section names the release it was re-checked for, and a
    version bump is refused until it names the new one, so the page drawn from
    it is republished with each release."""
    text = (_REPO_ROOT / "TASKS.md").read_text(encoding="utf-8")
    found = re.findall(
        r"^\*\*Roadmap checked for release (\d+\.\d+\.\d+)\.\*\*", text, re.MULTILINE
    )
    assert len(found) == 1, f"TASKS.md must carry one roadmap check line; found {found}"
    assert found[0] == __version__, (
        f"TASKS.md's roadmap was last checked for {found[0]}, and this is "
        f"{__version__}: re-check the roadmap section and republish its page, "
        "then move the line"
    )


# --- §3 A version number must be backed by field evidence --------------------
#
# Maintainer ruling, 2026-08-19: the gate to 1.0.0 was implicitly "the suite is
# green", and that is a claim about this repository on a CI runner rather than
# about the software in somebody's hands. The thresholds and the reasoning live in
# `docs/testing.md` §5B; this is the half that runs.

_LEDGER_START = "<!-- FIELD-EVIDENCE-TABLE:"
_LEDGER_END = "<!-- END-FIELD-EVIDENCE-TABLE -->"

#: Distinct people / machines / distros a 0.9.0 claim needs ("ready for people who
#: are not us"; 1.0.0's bar until 2026-12-09, the owner: *"we sould probably move
#: the 1.0.0 goal to make it 0.9.0 since its still pretty unfinished"*). A floor,
#: not a target — raise it freely; it may not be lowered without the maintainer,
#: since lowering it is how a coverage bar becomes a formality.
MIN_PEOPLE_FOR_0_9: int = 2
MIN_MACHINES_FOR_0_9: int = 3
MIN_DISTROS_FOR_0_9: int = 3

#: Complete hardware passes a 0.8.1 claim needs. Two, because one is a data point
#: and two is the first evidence it was not luck.
#:
#: **0.8.1, not 0.9.1, from 2026-10-12** (maintainer ruling): *"if we get a second
#: green run on a different drive/rig, it should bump to 0.8.1, not 0.9.1"*. The bar
#: is unchanged; the version it unlocks moved down, so every version from 0.8.1 up
#: now needs it. Nothing became easier to reach: 0.8.1 to 0.9.0 used to need only
#: what 0.7.100 needed.
MIN_FULL_GREEN_FOR_0_8_1: int = 2

#: Distinct machines and distros a 0.8.1 claim ALSO needs (maintainer ruling,
#: 2026-09-13): *"me passing full tests, even if different, on the same version of
#: linux and hardware should not allow a 0.9.1"*.
#:
#: **The rule genuinely changed here — this was not a restatement.** Until today
#: §5B put every diversity clause on 1.0.0 and 0.9.1 was a pure count, so two
#: green sheets from one rig satisfied *"feature-complete and internally proven"*.
#: Two passes on one machine and one distro measure the same configuration twice:
#: they are evidence against luck, which is what the count was for, and no
#: evidence at all against *"green because of something true only of this rig"*.
#:
#: Deliberately BELOW the 0.9.0 floors (2 people / 3 machines / 3 distros) so the
#: two bars stay distinct. Collapsing them would delete the intermediate
#: milestone, which is the failure mode of tightening a gate by copying the next
#: one up.
MIN_MACHINES_FOR_0_8_1: int = 2
MIN_DISTROS_FOR_0_8_1: int = 2


def _version_tuple(text: str) -> tuple[int, int, int]:
    """(major, minor, patch) from a version string, ignoring any suffix."""
    parts = re.split(r"[^0-9]+", text.strip())
    nums = [int(p) for p in parts if p][:3]
    while len(nums) < 3:
        nums.append(0)
    return (nums[0], nums[1], nums[2])


def _read_ledger() -> list[dict[str, str]]:
    """Parse the field-evidence table out of `docs/testing.md`. Never guesses.

    A row is only counted when it has the full column set, so a malformed line
    is dropped rather than silently contributing a blank machine or a blank
    verdict — which is how a coverage count gets inflated by a typo.
    """
    doc = (_REPO_ROOT / "docs" / "testing.md").read_text(encoding="utf-8")
    assert _LEDGER_START in doc and _LEDGER_END in doc, (
        "the field-evidence table is missing from docs/testing.md — the version "
        "gate has no input, and a gate with no input passes by finding nothing"
    )
    block = doc.split(_LEDGER_START, 1)[1].split(_LEDGER_END, 1)[0]
    rows: list[dict[str, str]] = []
    for line in block.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) != 6:
            continue
        if cells[0] in {"date", "---"} or set(cells[0]) <= {"-"}:
            continue  # header or separator
        rows.append(
            dict(
                zip(
                    ("date", "version", "person", "machine", "distro", "result"),
                    cells,
                    strict=True,
                )
            )
        )
    return rows


def test_the_field_evidence_ledger_parses_and_is_not_empty() -> None:
    """The floor for the two gates below, and the reason they cannot be vacuous.

    Both gates count rows. A gate that counts rows in a table nobody can parse
    counts zero and — depending on which way the comparison runs — either fires
    constantly or never fires at all. So the parse is asserted separately, with a
    non-emptiness floor, before anything is concluded from the numbers.
    """
    rows = _read_ledger()
    assert rows, (
        "the field-evidence ledger parsed to ZERO rows. Either the table in "
        "docs/testing.md §5B is empty or its column layout changed and this "
        "parser no longer matches it."
    )
    assert all(r["result"] in {"full-green", "partial"} for r in rows), (
        "a ledger row carries a verdict outside {full-green, partial}: "
        f"{sorted({r['result'] for r in rows})}. An unrecognised verdict is not a "
        "pass, and spelling it freely is how one becomes one."
    )


def test_an_0_8_1_claim_needs_two_complete_hardware_passes() -> None:
    """0.8.1+ asserts "internally proven", which means EVERY test green, twice.

    "All at once" is the whole rule. A run of `pass=55 fail=5` whose five failures
    are each separately explained is not a pass — explaining a failure is how you
    fix it, not how you count it. Measured reason: the 2026-08-19 run's five
    failures all descended from ONE defect nobody knew existed, and a looser rule
    would have waved every one of them through as understood.
    """
    if _version_tuple(__version__) < (0, 8, 1):
        pytest.skip(f"v{__version__} makes no 0.8.1+ claim yet")
    passes = [r for r in _read_ledger() if r["result"] == "full-green"]
    shortfalls: list[str] = []
    if len(passes) < MIN_FULL_GREEN_FOR_0_8_1:
        shortfalls.append(
            f"{len(passes)} complete pass(es), need {MIN_FULL_GREEN_FOR_0_8_1}"
        )
    # DIVERSITY IS COUNTED OVER THE FULL-GREEN ROWS, not over the whole ledger.
    #
    # The 1.0.0 gate below counts across every row including `partial` ones, and
    # that is right for it: a partial run on someone else's machine is still
    # evidence that someone else's machine was tried. It is NOT right here. This
    # bar is about the passes themselves, so a second machine that only ever
    # produced a partial must not satisfy it — that would let a green sheet from
    # one rig borrow coverage from a failure on another.
    machines = {r["machine"].lower() for r in passes}
    distros = {r["distro"].lower() for r in passes}
    if len(machines) < MIN_MACHINES_FOR_0_8_1:
        shortfalls.append(
            f"{len(machines)} machine(s) among the passes, "
            f"need {MIN_MACHINES_FOR_0_8_1}"
        )
    if len(distros) < MIN_DISTROS_FOR_0_8_1:
        shortfalls.append(
            f"{len(distros)} distro(s) among the passes, need {MIN_DISTROS_FOR_0_8_1}"
        )
    assert not shortfalls, (
        f"v{__version__} claims 0.8.1+ ('feature-complete and internally proven') "
        "on " + "; ".join(shortfalls) + ". Two passes on ONE machine and ONE "
        "distro measure the same configuration twice — evidence against luck, "
        "and none against 'green because of something true only of this rig' "
        "(maintainer ruling, 2026-09-13). Record real runs in docs/testing.md "
        "§5B, or drop the version back."
    )


#: Whether 1.0.0 has a bar. False from 2026-12-09, when the field-evidence bar
#: moved down to 0.9.0 and the owner had not yet named what 1.0.0 claims; set True
#: only in the commit that writes that bar into `docs/testing.md` §5B and a gate
#: for it here.
ONE_POINT_OH_HAS_A_BAR: bool = False


def test_no_version_claims_1_0_until_its_bar_is_named() -> None:
    """1.0.0 claims something not yet written down, so nothing can earn it.

    The owner, 2026-12-09, chose *"0.9.0 takes 1.0's bar (Recommended)"*, which
    left 1.0.0 without one. A version with no bar is the claim §5B exists to
    stop, so the gate refuses it outright rather than letting it pass by having
    nothing to check.
    """
    if ONE_POINT_OH_HAS_A_BAR:
        pytest.skip("1.0.0 has a bar; its own gate holds it")
    assert _version_tuple(__version__) < (1, 0, 0), (
        f"v{__version__} claims 1.0.0, which has no bar yet (docs/testing.md §5B, "
        "amended 2026-12-09): the owner names what 1.0.0 claims first, and this "
        "file gains a gate for it in the same commit."
    )


def test_a_0_9_claim_needs_evidence_from_beyond_the_maintainers_rig() -> None:
    """0.9.0 asserts "ready for people who are not us", and that is a COVERAGE bar.

    It is the one threshold that more diligence here cannot clear: the maintainer's
    rig is one configuration out of every configuration a user might have. Written
    down rather than left to release-time judgement precisely because the
    temptation at 0.8.9 will be to reason that things seem fine. 1.0.0's bar until
    2026-12-09.
    """
    if _version_tuple(__version__) < (0, 9, 0):
        pytest.skip(f"v{__version__} makes no 0.9 claim yet")
    rows = _read_ledger()
    people = {r["person"].lower() for r in rows}
    machines = {r["machine"].lower() for r in rows}
    distros = {r["distro"].lower() for r in rows}
    shortfalls = []
    if len(people) < MIN_PEOPLE_FOR_0_9:
        shortfalls.append(f"{len(people)} person/people (need {MIN_PEOPLE_FOR_0_9})")
    if len(machines) < MIN_MACHINES_FOR_0_9:
        shortfalls.append(f"{len(machines)} machine(s) (need {MIN_MACHINES_FOR_0_9})")
    if len(distros) < MIN_DISTROS_FOR_0_9:
        shortfalls.append(f"{len(distros)} distro(s) (need {MIN_DISTROS_FOR_0_9})")
    assert not shortfalls, (
        f"v{__version__} claims 0.9.0 — 'ready for people who are not us' — on "
        + ", ".join(shortfalls)
        + ". That is a coverage bar, not a quality bar: it moves only with other "
        "people's hardware. Record real runs in docs/testing.md §5B."
    )


def test_the_version_gates_can_actually_fail() -> None:
    """Non-triviality floor: both gates above SKIP at the current version.

    A skipped test is indistinguishable from a passing one in a summary, so the
    thresholds are exercised directly against a ledger that cannot satisfy them.
    Without this, a parser that returned `[]` forever would leave both gates
    green the day the version is bumped — the "satisfied by finding nothing"
    shape §5B was written to avoid.
    """
    empty: list[dict[str, str]] = []
    assert len([r for r in empty if r["result"] == "full-green"]) < (
        MIN_FULL_GREEN_FOR_0_8_1
    ), "an empty ledger must not satisfy the 0.8.1 bar"
    # THE REAL LEDGER MUST NOT ALREADY SATISFY 0.8.1 EITHER. Without this the
    # diversity clause added on 2026-09-13 could be silently vacuous: the gate
    # skips below 0.8.1, so nothing would notice if it were satisfiable today.
    real_passes = [r for r in _read_ledger() if r["result"] == "full-green"]
    assert (
        len(real_passes) < MIN_FULL_GREEN_FOR_0_8_1
        or len({r["machine"].lower() for r in real_passes}) < MIN_MACHINES_FOR_0_8_1
        or len({r["distro"].lower() for r in real_passes}) < MIN_DISTROS_FOR_0_8_1
    ), (
        "the ledger ALREADY satisfies the 0.8.1 bar, so that gate can no longer "
        "fail and is not testing anything. Either the bar needs raising or the "
        "version needs bumping — but it must not sit satisfied and skipped."
    )
    assert len({r["machine"] for r in empty}) < MIN_MACHINES_FOR_0_9, (
        "an empty ledger must not satisfy the 0.9.0 coverage bar"
    )
    # And the real ledger must not *already* satisfy 0.9 — if it did, the gate
    # would be decorative today and nobody would notice until it mattered.
    rows = _read_ledger()
    assert len({r["machine"].lower() for r in rows}) < MIN_MACHINES_FOR_0_9, (
        "the ledger already meets the 0.9 machine bar; either that is real (in "
        "which case raise the floor or delete this assertion deliberately) or a "
        "row is fabricated"
    )


# =============================================================================
# §4 — the front page's FACTS, not just its version number
# (§3 is the field-evidence ledger, above. This was numbered §3 when it landed
#  in 4d85884 — a collision in the same file, found by the doc audit an hour
#  later. Section numbers in a 700-line file are exactly the kind of fact that
#  is easier to duplicate than to notice.)
# =============================================================================
# **Why this section exists, and why it belongs in THIS file rather than a new
# one.** On 2026-08-27 the maintainer read the README and found it out of date.
# Every existing gate was green:
#
#   * the doc-stamp gate passed, because the stamp really was v0.6.30 — the file
#     HAD been edited (restamped) in the release commit. A stamp records *when a
#     doc was edited*, so an accurate stamp beside stale prose is exactly what it
#     is designed to report.
#   * §1 above passed, because it compares MINORS: `_current_minor()` returns
#     (0, 6) and `_claimed_minor("0.6.27")` also returns (0, 6), so
#     `(0,6) < (0,6)` is False. That is defensible as designed — the bug §1 was
#     built for was v0.5.x surviving the whole v0.6 line — but it is structurally
#     blind to patch-level drift.
#
# Meanwhile the status banner said three things that were false: the version, the
# handshake round state ("round 14 is open" — it had closed), and which cyanrip
# build gets installed (`ddf7ac3`, three pins behind `d9c058c`). Two of those
# three are DERIVABLE FROM CODE with no judgement at all, which makes them
# checkable rather than merely reviewable.
#
# So this is the same move made in `fork_source` on the same day, extended to the
# front page: **one predicate, N callers.** The README does not get to hold its
# own opinion about whether a round is open, any more than three code paths did.
#
# Scope is deliberate, and stated rather than implied: only *present-tense claims
# about the current state* in the user-facing docs. A CONDITIONAL ("no release
# while a round is open") is a rule and is correct; historical prose ("round 8
# approved `ddf7ac3`") is a record and is correct. Both are common in this repo
# and a check that fired on them would be switched off within a week.
#
# **The pin and round gates that used to live here were deleted on 2026-10-07**,
# with the copies they policed. The maintainer ruled the docs "much too formal"
# and chose to stop hand-copying the ripper pin, its build tag, the approving round
# and the approved app version into prose: README, `DEPENDENCIES.md`'s cyanrip row,
# the hardware checklist, `docs/rig-session.md`'s header and the standing status now
# point at Help → About, `deps/fork_source.py`, `handshake_approval.py` and the
# generated map in `DEPENDENCIES.md` instead. A gate whose only job is to keep a
# copy in step with code has nothing to check once the copy is gone, and the cheaper
# fix for a claim that decays on every pin move is not to make it. What stays is
# the version (the banner below) and the open-round sweep, which forbids a stale
# claim without requiring anyone to write one. `docs/testing.md` §5.bn has the
# history of the deleted gates.

#: A DECLARATIVE assertion that a round is open right now. The lookbehinds keep
#: conditionals out: "while a round is open" and "during an open round" state
#: when something holds and are correct.
_OPEN_ROUND_CLAIM = re.compile(
    r"(?<!\bwhile )(?<!\bduring an )(?<!\bif )"
    r"(?:round \d{1,3} is open"
    r"|round \d{1,3} is still open"
    r"|a round is (?:currently )?open"
    r"|round \d{1,3} remains open)",
    re.IGNORECASE,
)


def _user_facing_text() -> dict[str, str]:
    return {
        doc: (_REPO_ROOT / doc).read_text(encoding="utf-8") for doc in USER_FACING_DOCS
    }


def test_the_status_banner_names_the_EXACT_current_version() -> None:
    """§1 compares minors, so v0.6.27 survived a bump to v0.6.30. This does not.

    Patch-level drift matters on this particular line because it is the first
    thing a stranger reads, and a release test reads it too. (Until 2026-10-07 the
    banner also carried the ripper pin and the round state, which drifted with the
    number; it now points at Help → About for those instead of copying them.)

    **It must find a banner to compare (2026-09-25).** The loop used to be the
    whole test, so a banner reworded out of the pattern's reach — `**Status
    (v0.6.59) — …` — was simply not iterated, and a stale version passed
    (revert-probed). The README carries exactly one banner today; the floor is
    that the README yields at least one, read with the SAME `_STATUS_BANNER`
    object the §1 sweep and its floor use.
    """
    examined: dict[str, int] = {}
    for doc, text in _user_facing_text().items():
        examined[doc] = 0
        for match in _STATUS_BANNER.finditer(text):
            examined[doc] += 1
            claimed = match.group("ver")
            assert claimed == __version__, (
                f"{doc}: the status banner says v{claimed} but __version__ is "
                f"{__version__}. §1 above cannot see this — it compares minors "
                f"only."
            )
    assert examined.get("README.md", 0) >= 1, (
        f"no status banner found in README.md (examined per doc: {examined}) — "
        "either the banner was reworded out of _STATUS_BANNER's reach or it was "
        "removed. An exact-version check over no banner cannot fail."
    )


def test_the_readme_may_not_CLAIM_a_full_green_the_ledger_does_not_carry() -> None:
    """The false-claims class, in the document a stranger reads first.

    The README's hardware paragraph announced *"the first full green … the first
    `full-green` row this project's field-evidence ledger has ever carried"* and
    *"`0.7.100` is gated on a full hardware pass, which this is"* — for a run
    whose ledger row had been re-graded `partial` on the maintainer's ruling a
    week before, in the same commit that wrote *"Six rows, six partial, zero
    full-green. No full-green pass has been achieved."*

    Nothing could see it: the doc-stamp gate records WHEN a page was edited, and
    the README was edited for 0.6.52 while its hardware paragraph expired
    independently. §1 of this file compares VERSION strings. Neither reads the
    ledger the claim is about.

    Derived from the same table `_read_ledger` already parses, so the gate lifts
    the moment a run actually earns a full-green row.
    """
    rows = _read_ledger()
    assert rows, "the ledger is empty — the gate below would pass over nothing"
    full_green = [r for r in rows if r["result"] == "full-green"]
    if full_green:
        return  # the claim is available to make; this gate has nothing to say

    # PLANNING.md joined the corpus 2026-09-22: its KDD-35 status line said
    # *"the ledger's first `full-green` row exists"* for nine days after that row
    # was re-graded, and the backticks alone kept it out of the pattern. A status
    # line in the design log is read as current by whoever picks up the next
    # version-bump question, which is exactly the reader this gate protects.
    corpus = {**_user_facing_text(), **_ledger_status_text()}
    offenders: list[str] = []
    for doc, text in corpus.items():
        for match in re.finditer(
            r"(?:the )?first `?full[ -]green`?|`?full[ -]green`? row this project"
            r"|first `?full[ -]green`? row exists",
            text,
            re.I,
        ):
            line = text.count("\n", 0, match.start()) + 1
            offenders.append(f"{doc}:{line}: {match.group(0)!r}")
    assert not offenders, (
        "a user-facing doc claims a full-green hardware pass, but the "
        f"field-evidence ledger carries {len(rows)} row(s) and none of them is "
        "`full-green`:\n  " + "\n  ".join(offenders)
    )


#: Documents outside README/SECURITY that state the ledger's CURRENT contents.
#: PLANNING.md's KDD-35 carries a dated status line about the ledger; the gates
#: below read it because a stale one there is read as current by the next person
#: asking whether a version bump is supported.
_LEDGER_STATUS_DOCS: tuple[str, ...] = ("PLANNING.md",)

_NUMBER_WORDS: dict[str, int] = {
    word: n
    for n, word in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve "
        "thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
    )
}
_TENS_WORDS: dict[str, int] = {
    word: 10 * n
    for n, word in enumerate(
        "twenty thirty forty fifty sixty seventy eighty ninety".split(), start=2
    )
}


def _number_from_words(token: str) -> int | None:
    """``"nineteen"`` -> 19, ``"twenty-one"`` -> 21; ``None`` if not a number.

    The ledger passed twenty rows on 2026-10-16. Until then this read only up to
    ``"twenty"``, and the caller skipped any word it could not read, so a count
    written ``"twenty-one"`` would have been passed over rather than checked.
    """
    if token in _NUMBER_WORDS:
        return _NUMBER_WORDS[token]
    tens, _, unit = token.partition("-")
    if tens not in _TENS_WORDS:
        return None
    if not unit:
        return _TENS_WORDS[tens]
    ones = _NUMBER_WORDS.get(unit)
    return _TENS_WORDS[tens] + ones if ones is not None and 0 < ones < 10 else None


def _ledger_status_text() -> dict[str, str]:
    return {
        doc: (_REPO_ROOT / doc).read_text(encoding="utf-8")
        for doc in _LEDGER_STATUS_DOCS
    }


def test_a_doc_that_COUNTS_the_ledger_rows_counts_them_correctly() -> None:
    """The README said *"the field-evidence ledger carries six rows"* in the same
    release that added the seventh — v0.6.53, found by the 2026-09-22 document
    audit. The full-green gate above could not see it: it asks whether a pass is
    CLAIMED, not whether the table is DESCRIBED correctly, and a row count is the
    number a reader uses to judge how much evidence exists.

    Floor: at least one count claim must be found, so a rewording that escapes the
    pattern turns this red instead of leaving it passing over nothing.
    """
    rows = _read_ledger()
    assert rows, "the ledger is empty — the gate below would pass over nothing"
    corpus = {**_user_facing_text(), **_ledger_status_text()}
    claims = 0
    wrong: list[str] = []
    for doc, text in corpus.items():
        for match in re.finditer(
            r"ledger (?:carries|holds|has) \**(?P<n>\d+|[a-z]+(?:-[a-z]+)?)\** rows",
            text,
            re.I,
        ):
            token = match.group("n").lower()
            claimed = int(token) if token.isdigit() else _number_from_words(token)
            line = text.count("\n", 0, match.start()) + 1
            claims += 1
            if claimed is None:
                # A count this cannot read is not a count it checked.
                wrong.append(f"{doc}:{line} says {token!r}, which this cannot read")
            elif claimed != len(rows):
                wrong.append(f"{doc}:{line} says {claimed}, the ledger has {len(rows)}")
    assert claims >= 1, (
        "no ledger row-count claim found in README/SECURITY/PLANNING — if the "
        "sentence was reworded, update the pattern rather than let this pass "
        "over nothing"
    )
    assert not wrong, "a doc miscounts the field-evidence ledger:\n  " + "\n  ".join(
        wrong
    )


def test_the_readme_section_counts_match_the_severity_table() -> None:
    """The README printed *"17 sections are archival, 3 are UX"* — which is wrong
    twice: the table says 4 UX, and 17 + 3 does not reach the 21 sections the same
    paragraph implies.

    Both numbers move when a section is added or re-graded (K3 and K4 both moved
    in September), and nothing compared the prose to the table.
    """
    severity = (_REPO_ROOT / "docs" / "testing.md").read_text(encoding="utf-8")
    block = severity.split("<!-- ACCEPTANCE-SEVERITY-TABLE:", 1)[1].split(
        "<!-- END-ACCEPTANCE-SEVERITY-TABLE -->", 1
    )[0]
    rows = re.findall(r"^\|\s*([A-Z0-9]+)\s*\|\s*(ARCHIVAL|UX)\s*\|", block, re.M)
    assert len(rows) >= 15, f"only {len(rows)} severity rows parsed"
    archival = sum(1 for _, sev in rows if sev == "ARCHIVAL")
    ux = sum(1 for _, sev in rows if sev == "UX")

    for doc, text in _user_facing_text().items():
        for match in re.finditer(
            r"(?P<a>\d+)\s+are archival and\s+(?P<u>\d+)\s+are UX"
            r"|(?P<a2>\d+)\s+sections are archival,\s*(?P<u2>\d+)\s+are UX",
            text,
        ):
            claimed_a = int(match.group("a") or match.group("a2"))
            claimed_u = int(match.group("u") or match.group("u2"))
            line = text.count("\n", 0, match.start()) + 1
            assert (claimed_a, claimed_u) == (archival, ux), (
                f"{doc}:{line} says {claimed_a} archival / {claimed_u} UX; the "
                f"severity table in docs/testing.md has {archival} / {ux}"
            )


def test_no_user_facing_doc_ASSERTS_an_open_round_when_none_is_open() -> None:
    """The README said *"round 14 is open"* after round 14 closed GO/GO.

    **Delegated, not restated.** The answer comes from
    `fork_source.a_round_is_reviewing_a_build()` — the single predicate three code
    surfaces were unified onto the same day — so the front page cannot hold a
    different opinion from the app. That is the whole point: this was three
    implementations, then four once the README was counted.

    A conditional ("no release while a round is open") is a RULE and is correct;
    the lookbehinds keep it out.
    """
    from platterpus.deps import fork_source

    if fork_source.a_round_is_reviewing_a_build():
        pytest.skip(
            f"a round IS open (PIN_UNDER_REVIEW={fork_source.PIN_UNDER_REVIEW} != "
            f"FORK_PIN={fork_source.FORK_PIN}), so an open-round claim is correct "
            "here. The converse — a doc claiming CLOSED while a round is open — is "
            "not checked: since 2026-10-07 the user-facing docs state no round at "
            "all, and point at Help → About instead."
        )

    offenders: list[str] = []
    for doc, text in _user_facing_text().items():
        for match in _OPEN_ROUND_CLAIM.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            offenders.append(f"{doc}:{line}: {match.group(0)!r}")
    assert not offenders, (
        "these assert a handshake round is OPEN, but no round is: "
        f"PIN_UNDER_REVIEW == FORK_PIN == {fork_source.FORK_PIN}, and "
        "`handshake.py --status` reports every round CLOSED.\n  "
        + "\n  ".join(offenders)
        + "\nA CONDITIONAL phrasing ('while a round is open') is a rule, is "
        "correct, and is not matched."
    )


#: A claim that the *approved pair* was proven on hardware. The round approves a
#: PAIR — a ripper pin AND a named Platterpus version — so a run on any other app
#: version is evidence about the RIPPER, not about the pair.
#:
#: Deliberately narrow. "the pair" / "the approved pair" / "the round-N pair" next
#: to a verification verb is the claim; a run reported as evidence about the pin
#: ("fe4d2c4 passed on hardware") is correct and is not matched.
_APPROVED_PAIR_PROVEN_CLAIM = re.compile(
    r"(?:the\s+)?(?:approved\s+pair|round[-\s]?\d+\s+pair|pair\s+round[-\s]?\d+\s+approved)"
    r"[^.\n]{0,80}?"
    r"\b(?:verified|proven|validated|confirmed|passed|green)\b"
    r"[^.\n]{0,40}?\b(?:on\s+)?(?:hardware|a\s+drive|the\s+rig|real\s+disc)",
    re.IGNORECASE,
)


#: Where a hardware result actually gets WRITTEN UP — which is not where
#: `USER_FACING_DOCS` points. That set is README + SECURITY, the two pages a user
#: reads; a run is written up in the session log, the task list and the handshake
#: record long before it reaches either. Guarding only the front page would have
#: been a sweep whose name promised the write-up and whose population excluded it.
#: `CHANGELOG.md` is the live file, where a write-up is made; its releases 0.6.66 and
#: older (`docs/archive/changelog-to-0.6.66.md` since 2026-12-20, TASKS R237) are left
#: out, as the session log's archive is: nobody writes there, so no new claim can
#: appear in it, and each claim it holds is dated by its release's heading.
_RUN_WRITEUP_DOCS: tuple[str, ...] = (
    "README.md",
    "TASKS.md",
    "CHANGELOG.md",
    "docs/session-log.md",
    "docs/cyanrip-handshake.md",
    "docs/testing.md",
)


#: A fenced code block, stripped before matching.
_FENCED_BLOCK = re.compile(r"^```.*?^```", re.MULTILINE | re.DOTALL)
#: A double-quoted span. Quoting a claim is not making it.
#: Allows ONE line break inside the span: prose wraps, so a quoted sentence in a
#: CHANGELOG bullet routinely straddles two lines. Caught the second time this
#: gate ran — on its own changelog entry, which quotes the forbidden sentence in
#: order to say it would be false. Bounded to one newline so an unbalanced quote
#: cannot swallow a following paragraph.
_QUOTED_SPAN = re.compile(
    r"[\"\u201c\u201d][^\"\u201c\u201d\n]{0,200}"
    r"(?:\n[^\"\u201c\u201d\n]{0,200})?[\"\u201c\u201d]"
)


def _assertions_only(text: str) -> str:
    """Blank out what a document QUOTES, keeping what it STATES.

    The same rule `handshake.py` applies to the wire header, and for the same
    reason it was needed there: **a document warning against a claim is the most
    likely place that claim appears verbatim.** This gate proved it immediately —
    the `TASKS.md` row written to record the constraint quoted the forbidden
    sentence to say *do not write this*, and the first run flagged it.

    Blanked, not deleted, so reported line numbers stay true to the file.

    The evasion this permits — writing the false claim inside quotes — is the
    shape the gate is content to miss: a quoted sentence reads as a citation, and
    what it exists to stop is a *write-up asserting* the pair was proven.
    """

    def blank(match: re.Match[str]) -> str:
        return re.sub(r"[^\n]", " ", match.group(0))

    return _QUOTED_SPAN.sub(blank, _FENCED_BLOCK.sub(blank, text))


def _run_writeup_text() -> dict[str, str]:
    """Read the write-up docs, skipping any that have been retired.

    Tolerant of absence on purpose: this list names documents by path, and a gate
    that dies when one is renamed gets deleted rather than fixed. The floor below
    is what stops tolerance becoming vacuity.
    """
    found = {
        doc: (_REPO_ROOT / doc).read_text(encoding="utf-8")
        for doc in _RUN_WRITEUP_DOCS
        if (_REPO_ROOT / doc).is_file()
    }
    # A POPULATION FLOOR, because every other clause here can be satisfied by
    # finding nothing. If the paths rot, this fails loudly instead of passing.
    assert len(found) >= 4, (
        f"only {len(found)} of {len(_RUN_WRITEUP_DOCS)} write-up docs resolve "
        f"({sorted(found)}) — the sweep has lost its population and would pass "
        "by not looking. Fix the paths rather than lowering this floor."
    )
    return found


def test_no_doc_claims_the_APPROVED_PAIR_was_proven_while_the_app_has_moved_past_it() -> (
    None
):
    """A hardware run on an app version the round never approved is evidence
    about the RIPPER, not about the pair — and the write-up is where that slips.

    **The fork asked for this in the record before any artifact exists**, which is
    the right time: once a green run is in hand, "the round-17 pair verified on
    hardware" is the sentence that writes itself, and it would be false. Round 17
    approved (`fe4d2c4`, Platterpus **0.6.46**); the run is on **0.6.47**, because
    the pin roll that makes their published build report `approved` is itself
    0.6.47. So the pair under test is not the pair the round approved.

    **This is a NEW STATE the pin roll created**, which is the question `CLAUDE.md`
    asks of every fix: `APPROVED_FOR_PLATTERPUS_VERSION` and `__version__` had
    always been allowed to diverge in principle, and until now nothing depended on
    anyone noticing. The moment a hardware run is interpreted, it does.

    Skips when the two agree, because then the claim is simply true and a gate
    that fires on a correct sentence teaches people to route around it.
    """
    from platterpus import __version__
    from platterpus.handshake_approval import APPROVED_FOR_PLATTERPUS_VERSION

    if APPROVED_FOR_PLATTERPUS_VERSION == __version__:
        pytest.skip(
            f"the running app ({__version__}) IS the version the current pin was "
            "approved for, so a claim about 'the approved pair' is accurate here."
        )

    offenders: list[str] = []
    for doc, text in _run_writeup_text().items():
        for match in _APPROVED_PAIR_PROVEN_CLAIM.finditer(_assertions_only(text)):
            line = text.count("\n", 0, match.start()) + 1
            offenders.append(f"{doc}:{line}: {match.group(0)!r}")
    assert not offenders, (
        "these claim the handshake-APPROVED PAIR was proven on hardware, but the "
        f"app has moved past it: the round approved Platterpus "
        f"{APPROVED_FOR_PLATTERPUS_VERSION} and this build is {__version__}.\n  "
        + "\n  ".join(offenders)
        + "\nA run on this build is evidence about the RIPPER PIN. Say that "
        "instead — naming the pin is accurate and is not matched."
    )


def test_the_approved_pair_pattern_catches_the_sentence_it_exists_to_stop() -> None:
    """Non-triviality. A prose gate that matches nothing is decoration, and this
    one is guarding a sentence nobody has written yet — so the only evidence it
    works is feeding it the sentence deliberately.
    """
    caught = "the round-17 pair verified on hardware with zero failures"
    assert _APPROVED_PAIR_PROVEN_CLAIM.search(caught), (
        "the pattern no longer catches the exact claim it was written for"
    )
    # And the sentence we DO want written must pass, or the gate pushes authors
    # toward vagueness instead of precision.
    allowed = "fe4d2c4 passed on hardware; this is evidence about the pin, not the pair"
    assert not _APPROVED_PAIR_PROVEN_CLAIM.search(allowed), (
        "the pattern fires on a correctly-scoped claim about the PIN, which would "
        "make the honest sentence unwritable"
    )

    # QUOTED IS NOT ASSERTED, and both directions are pinned. The first run of
    # this gate failed on the TASKS.md row written to record the rule, because
    # that row quotes the sentence in order to forbid it.
    quoting = 'do not write "the round-17 pair verified on hardware" — it is false'
    assert not _APPROVED_PAIR_PROVEN_CLAIM.search(_assertions_only(quoting)), (
        "a document that QUOTES the claim in order to warn against it is flagged, "
        "which makes the warning unwritable"
    )
    # A QUOTE THAT WRAPS IS STILL A QUOTE. Prose reflows, so the quoted sentence
    # lands across two lines as often as not — which is how this gate failed on
    # its own changelog entry the second time it ran.
    wrapped = 'never write "the round-17 pair verified on\nhardware" — it is false'
    assert not _APPROVED_PAIR_PROVEN_CLAIM.search(_assertions_only(wrapped)), (
        "a quoted warning broken across two lines is flagged, so the rule cannot "
        "be written down in wrapped prose"
    )
    assert _APPROVED_PAIR_PROVEN_CLAIM.search(_assertions_only(caught)), (
        "stripping quotes has swallowed the bare assertion too — the gate would "
        "now pass by not looking"
    )


def test_the_banner_and_open_round_patterns_catch_the_text_that_actually_shipped() -> (
    None
):
    """Non-triviality, against the README's real line 9 as of 2026-08-27.

    That sentence carried three stale claims: the version, the round state and the
    installed pin. The pin gate went on 2026-10-07 with the copies it policed (see
    the §4 note above); the other two patterns are still in use, so they are still
    fed the shipped text verbatim, so a reworded pattern cannot go quiet.
    """
    shipped = (
        "> **Status: v0.6.27 — out of beta.** The ripper pairing is **jointly "
        "verified**: handshake rounds 8 through 13 are all closed with `GO` from "
        "both projects, and round 14 is open with a single close condition — one "
        "hardware acceptance pass on the released pair. This build still installs "
        "cyanrip `0.9.4-rc1+platterpus.5` (`ddf7ac3`), the build round 8 approved "
        "and rig-tested on real hardware."
    )

    # The shared object, not a copy of it: this is the non-triviality half of the
    # exact-version sweep, so it must exercise the regex that sweep runs.
    vers = [m.group("ver") for m in _STATUS_BANNER.finditer(shipped)]
    assert vers == ["0.6.27"], vers
    assert vers[0] != __version__, "pick a different sample; 0.6.27 is now current"

    assert _OPEN_ROUND_CLAIM.search(shipped), "the open-round pattern misses it"

    # And the conditionals that must NOT fire — without these the check would
    # demand rewrites of correct rules, which is how a gate gets switched off.
    for correct in (
        "no release, no pin switch while a round is open",
        "the pin is expected to differ during an open round",
        "if a round is open, the release waits",
        "round 8 approved `ddf7ac3` and it shipped in v0.6.4",
    ):
        assert not _OPEN_ROUND_CLAIM.search(correct), (
            f"the open-round pattern FALSELY flags a correct phrasing: {correct!r}"
        )


def test_the_ledger_count_reader_reads_compound_numbers() -> None:
    assert _number_from_words("nineteen") == 19
    assert _number_from_words("twenty") == 20
    assert _number_from_words("twenty-one") == 21
    assert _number_from_words("ninety-nine") == 99
    assert _number_from_words("twenty-zero") is None
    assert _number_from_words("several") is None
