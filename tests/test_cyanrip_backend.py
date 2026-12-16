"""Tests for the cyanrip backend (Phase 1: argv builder + drive scan).

The actual cyanrip execution is hardware-gated; here we test the pure argv
construction and the sysfs-based drive scan with injected paths.
"""

from __future__ import annotations

import logging
import re
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Final

import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

from platterpus.adapters.cyanrip_backend import (
    _TOKEN_MAP,
    DIAGNOSTICS_RECORD_PREFIX,
    CyanripImpl,
    _escape_meta_value,
    _metadata_args,
    restore_substituted_colons,
    scheme_from_template,
)
from platterpus.adapters.rip_backend import RipError, RipMetadata, TrackTag
from platterpus.settings_validation import (
    _KNOWN_TEMPLATE_TOKENS,
    _unknown_tokens,
    is_control_char,
)

#: Repo root, for loading `scripts/` helpers that are part of the contract
#: surface these tests assert on.
_REPO_ROOT = Path(__file__).resolve().parents[1]


class _FakeMetaflac:
    """Records tag reads/writes for the colon-restore tests."""

    def __init__(self, tags: dict[str, str]) -> None:
        self._tags = tags
        self.writes: list[dict[str, str]] = []

    def read_tags(self, path: Path) -> dict[str, str]:
        return dict(self._tags)

    def write_tags(self, path: Path, tags: dict[str, str]) -> None:
        self.writes.append(dict(tags))


def test_restore_substituted_colons_reverses_the_lookalike() -> None:
    """The ∶ (U+2236) fed to cyanrip is turned back into a real ':' in the tags
    — and only the affected key is rewritten (others left alone)."""
    mf = _FakeMetaflac(
        {"album": "Every Breath You Take∶ The Classics", "artist": "The Police"}
    )
    changed = restore_substituted_colons(mf, [Path("/x/01.flac")])
    assert changed == 1
    assert mf.writes == [{"album": "Every Breath You Take: The Classics"}]


def test_restore_substituted_colons_noop_without_lookalike() -> None:
    """A colon-free album is left completely untouched — no writes at all."""
    mf = _FakeMetaflac({"album": "Synchronicity", "artist": "The Police"})
    changed = restore_substituted_colons(mf, [Path("/x/01.flac"), Path("/x/02.flac")])
    assert changed == 0
    assert mf.writes == []


def _patch_run(monkeypatch, *, stdout: str = "", stderr: str = "", raises=None):
    """Stub the subprocess.run that cyanrip's info/version probes use.

    cyanrip's `_run` delegates to the shared `run_capture` helper in
    `rip_backend`, which itself now runs the child through a `KillableCommand` so
    the GUI can signal it. So the seam is that command's `run`, not
    `subprocess.run` (docs/testing.md §8: move the monkeypatch target to where the
    code now lives — this is the second such move for this helper).

    BOTH slots are stubbed: the disc probe runs in ``INFO_PROBE`` and, since
    2026-11-05, the version probe in its own ``RIPPER_VERSION_PROBE``, so a
    cancel aimed at one cannot kill the other.
    """
    import platterpus.adapters.rip_backend as mod

    def fake_run(argv, **kwargs):
        if raises is not None:
            raise raises
        return SimpleNamespace(returncode=0, stdout=stdout, stderr=stderr)

    monkeypatch.setattr(mod.INFO_PROBE, "run", fake_run)
    monkeypatch.setattr(mod.RIPPER_VERSION_PROBE, "run", fake_run)


def _impl() -> CyanripImpl:
    return CyanripImpl(binary_path="cyanrip")


# --- cache analysis (KDD-29) ----------------------------------------------


def test_supports_cache_analysis_and_offset_detection() -> None:
    impl = _impl()
    # The cache through cd-paranoia -A (KDD-29), the offset through cyanrip's own
    # -f from 2026-11-25 (TASKS R150, PLANNING KDD-50).
    assert impl.supports_cache_analysis() is True
    assert impl.supports_offset_detection() is True


def test_analyze_drive_delegates_to_cache_probe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from platterpus.adapters import cache_probe

    captured: list[str] = []

    def fake_probe(device: str, **kw):  # type: ignore[no-untyped-def]
        captured.append(device)
        return cache_probe.CacheProbeResult(defeat=True, cache_sectors=1024)

    monkeypatch.setattr(cache_probe, "probe_cache_defeat", fake_probe)
    assert _impl().analyze_drive("/dev/sr0") is True
    assert captured == ["/dev/sr0"]  # device forwarded to the probe


def test_analyze_drive_returns_none_when_probe_inconclusive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from platterpus.adapters import cache_probe

    monkeypatch.setattr(
        cache_probe,
        "probe_cache_defeat",
        lambda device, **kw: cache_probe.CacheProbeResult(defeat=None),
    )
    # Honest: an inconclusive probe yields None (rendered "(unknown)"), never a
    # fabricated verdict.
    assert _impl().analyze_drive("/dev/sr0") is None


# --- rip argv builder -----------------------------------------------------


def test_rip_argv_known_disc_with_offset() -> None:
    argv = _impl()._build_rip_argv(
        "/dev/sr0",
        unknown=False,
        cover_art="embed",
        max_retries=5,
        read_offset_override=667,
    )
    assert argv[0] == "cyanrip"
    assert "-d" in argv and argv[argv.index("-d") + 1] == "/dev/sr0"
    # cyanrip applies the offset itself via -s (no >587 offset bug, which the
    # previous backend had).
    assert "-s" in argv and argv[argv.index("-s") + 1] == "667"
    assert "-o" in argv and argv[argv.index("-o") + 1] == "flac"
    assert "-r" in argv and argv[argv.index("-r") + 1] == "5"
    # MusicBrainz is ALWAYS off — the GUI feeds tags via -a/-t instead
    # (KDD-18 metadata model; keeps the rip offline + deterministic).
    assert "-N" in argv
    # -G IS ALWAYS SENT, cover art wanted or not. It used to be conditional, on
    # the reading "let the ripper embed art when the user wants art" — which
    # nothing else in the program agreed with: `main_window_rip` calls
    # `plan_actions(ripper_fetches_art=False)` with the constant hardcoded and the
    # GUI does the entire job itself. With `-N` the ripper cannot resolve a release
    # anyway, so every art-enabled rip printed "No MusicBrainz release ID at cover
    # art lookup, cannot search Cover Art DB!" into the archival log, followed by
    # "Album Art: none" (measured 2026-08-23).
    assert "-G" in argv, (
        "-G was dropped because the user wants cover art — but Platterpus always "
        "fetches and embeds art itself, so the ripper must always be told not to"
    )
    # -U IS ALWAYS SENT too (2026-09-30): -G stops the embedding, and the
    # "cannot search Cover Art DB!" line is the Cover Art DB query's, which only -U
    # turns off (cyanrip@174a134:src/coverart.c:382-392). The fork measured -U
    # safe beside -N and -G: one log line fewer, every checksum identical (their
    # round 30 lap 5 S15).
    assert "-U" in argv, "the Cover Art DB query is back, and with it a noise line"
    # -W IS ALWAYS SENT (0.7.102, the maintainer's call, 2026-10-07): keep a
    # pre-emphasised disc's own samples. Without it cyanrip de-emphasises any track
    # the TOC flags (cyanrip@ca3f3ea:src/cyanrip_main.c:1816), altering the audio
    # so AccurateRip can never verify it; with it the cue carries FLAGS PRE
    # instead (src/cue_writer.c:187-188). -E (force de-emphasis) must never be sent
    # beside it: the two contradict.
    assert "-W" in argv, "cyanrip would de-emphasise a pre-emphasised disc again"
    assert "-E" not in argv


def test_rip_argv_unknown_disc_disables_musicbrainz() -> None:
    argv = _impl()._build_rip_argv(
        "/dev/sr0",
        unknown=True,
        cover_art="",
        max_retries=5,
        read_offset_override=667,
    )
    assert "-N" in argv  # unknown → disable MusicBrainz (no network needed)
    assert "-G" in argv  # no cover art → disable embedding (as ever)


def test_rip_argv_omits_offset_when_none() -> None:
    argv = _impl()._build_rip_argv(
        "/dev/sr0",
        unknown=False,
        cover_art="embed",
        max_retries=5,
        read_offset_override=None,
    )
    assert "-s" not in argv


def test_rip_argv_omits_secure_rerip_when_zero() -> None:
    # 0 = off: a clean disc gets no -Z, so the rip doesn't waste time
    # re-reading good tracks. This is the default.
    argv = _impl()._build_rip_argv(
        "/dev/sr0",
        unknown=False,
        cover_art="embed",
        max_retries=5,
        read_offset_override=667,
        secure_rerip_matches=0,
    )
    assert "-Z" not in argv


def test_rip_argv_passes_secure_rerip_when_set() -> None:
    # > 0 → cyanrip's -Z N (re-rip until N reads' checksums agree), for
    # marginal/damaged discs (EAC-parity item 1).
    argv = _impl()._build_rip_argv(
        "/dev/sr0",
        unknown=False,
        cover_art="embed",
        max_retries=5,
        read_offset_override=667,
        secure_rerip_matches=2,
    )
    assert "-Z" in argv and argv[argv.index("-Z") + 1] == "2"


def test_rip_argv_omits_read_speed_when_zero() -> None:
    # 0 (drive max / the ladder's first rung) → no -S; the drive picks.
    argv = _impl()._build_rip_argv(
        "/dev/sr0",
        unknown=False,
        cover_art="embed",
        max_retries=5,
        read_offset_override=667,
        read_speed=0,
    )
    assert "-S" not in argv


def test_rip_argv_passes_read_speed_when_set() -> None:
    # A positive speed → cyanrip's -S N (cap the drive read speed for this pass).
    argv = _impl()._build_rip_argv(
        "/dev/sr0",
        unknown=False,
        cover_art="embed",
        max_retries=5,
        read_offset_override=667,
        read_speed=8,
    )
    assert "-S" in argv and argv[argv.index("-S") + 1] == "8"


def test_rip_argv_omits_track_selection_by_default() -> None:
    # A whole-disc rip passes no -l; cyanrip rips everything.
    argv = _impl()._build_rip_argv(
        "/dev/sr0",
        unknown=False,
        cover_art="embed",
        max_retries=5,
        read_offset_override=667,
    )
    assert "-l" not in argv


def test_rip_argv_passes_track_subset_for_auto_fix() -> None:
    # The per-track auto-fix re-rip selects only the unstable tracks via -l.
    argv = _impl()._build_rip_argv(
        "/dev/sr0",
        unknown=False,
        cover_art="embed",
        max_retries=5,
        read_offset_override=667,
        only_tracks=(3, 5),
    )
    assert "-l" in argv and argv[argv.index("-l") + 1] == "3,5"


def test_rip_argv_always_disables_mb_and_feeds_gui_metadata() -> None:
    """KDD-18 metadata model: cyanrip never does its own MB lookup — the
    GUI's tags (release pick + user edits) are fed via -a/-t, offline."""
    meta = RipMetadata(
        album_artist="The Police",
        album_title="Greatest Hits",
        year="1992",
        genre="Rock",
        disc_number=1,
        total_discs=2,  # multi-disc → cyanrip gets `-c 1/2`
        tracks=(
            TrackTag(1, "Roxanne", "The Police", isrc="GBAAA0000001"),
            TrackTag(2, "Can't Stand Losing You"),
        ),
    )
    argv = _impl()._build_rip_argv(
        "/dev/sr0",
        unknown=False,
        cover_art="embed",
        max_retries=5,
        read_offset_override=667,
        release_id="1e477f68-c407-4eae-ad01-518528cedc2c",
        track_template="%A/%d/%t - %n",
        metadata=meta,
    )
    assert "-N" in argv  # even for a known disc
    album_arg = argv[argv.index("-a") + 1]
    assert "album=Greatest Hits" in album_arg
    assert "album_artist=The Police" in album_arg
    assert "date=1992" in album_arg
    assert "genre=Rock" in album_arg
    # The disc position is NOT an -a tag: it goes through cyanrip's own
    # `-c disc/totaldiscs`, which sets `disc` and `totaldiscs` as separate
    # integer keys. Folded into -a as "disc=1/2" it wrote the single Vorbis tag
    # DISCNUMBER=1/2 — the ID3 convention, not the Vorbis one — and dropped
    # totaldiscs entirely. See _disc_position.
    assert "disc=" not in album_arg
    assert argv[argv.index("-c") + 1] == "1/2"
    assert "musicbrainz_albumid=1e477f68-c407-4eae-ad01-518528cedc2c" in album_arg
    track_args = [argv[i + 1] for i, a in enumerate(argv) if a == "-t"]
    assert track_args[0] == "1=title=Roxanne:artist=The Police:isrc=GBAAA0000001"
    # No artist/isrc → those pairs are skipped; the ' is escaped for
    # av_get_token (which treats bare ' as a quote character).
    assert track_args[1] == "2=title=Can\\'t Stand Losing You"
    # Templates: dir part → -D, file part → -F, tokens translated.
    assert argv[argv.index("-D") + 1] == "{album_artist}/{album}"
    assert argv[argv.index("-F") + 1] == "{track} - {title}"


def test_rip_argv_no_metadata_omits_tag_flags() -> None:
    argv = _impl()._build_rip_argv(
        "/dev/sr0",
        unknown=True,
        cover_art="",
        max_retries=5,
        read_offset_override=None,
        release_id="",
        track_template="",
        metadata=None,
    )
    assert "-N" in argv
    assert "-a" not in argv and "-t" not in argv
    assert "-D" not in argv and "-F" not in argv


# --- metadata escaping (cyanrip parses -a/-t with av_dict_parse_string) ----


def test_meta_value_escaping_makes_separators_safe() -> None:
    r"""A colon is backslash-escaped now, NOT substituted (round 7 lap 31).

    **This assertion was the opposite way round until 2026-08-06, and the old
    version was correct when it was written** — which is why the reason is here
    rather than in a commit message. cyanrip's `append_missing_keys()` runs before
    `av_dict_parse_string()` and used to split on ':' naively, ignoring '\', so a
    backslash-escaped colon did not survive it: a real user's album became the
    folder "Every Breath You Take∶album_artist= The Classics" (2026-06-27). We
    substituted U+2236 RATIO instead.

    **Their code changed, and we verified that rather than taking the claim.** The
    fork told us in lap 30 that `\:` works. Our own docstring said otherwise, so
    we read both trees: `append_missing_keys` is now escape-aware ("minding
    \: and \= escapes"), and it is escape-aware **on upstream `master` too** —
    so this is safe on stock as well as the fork, which is what allowed the change
    to be unconditional instead of gated on a build tag.

    What it buys: cyanrip's `.cue` TITLE and its log's `album:` field carried the
    substitute and were the two artifacts we could never repair. Now the real
    colon goes in and comes back out. The folder name is unchanged — cyanrip
    still sanitises ':' out of paths itself, which is where U+2236 came from.
    """
    assert _escape_meta_value("Live: At The Met") == "Live\\: At The Met"
    assert "∶" not in _escape_meta_value("Every Breath You Take: The Classics")
    # Every colon is escaped, and none is replaced.
    assert _escape_meta_value("a:b:c") == "a\\:b\\:c"
    # The other tokenizer-special chars are unchanged in treatment.
    assert _escape_meta_value("a=b") == "a\\=b"
    assert _escape_meta_value("back\\slash") == "back\\\\slash"
    assert _escape_meta_value("It's") == "It\\'s"
    assert _escape_meta_value("plain") == "plain"


# --- The injection property: no value can break out of the escaping ---------
#
# Added 2026-08-20 during a security audit. The example-based test above pins the
# five cases we reasoned about; this pins the PROPERTY, which is the part that
# matters for a value we do not control.
#
# Album and track titles come from MusicBrainz — external input — and they are
# concatenated into cyanrip's `key=value:key=value` blobs. If any input could
# emit an UNESCAPED `:` or `=`, it could close its own field and open another:
# a title of `X:album_artist=Someone Else` would silently rewrite a different
# tag. That is not remote code execution (argv is a list, there is no shell —
# swept and confirmed in the same audit), but it is silent metadata forgery in
# an archival record, which for this project is the worse of the two.
#
# NOT a second implementation of the escaper. `_unescape` below is a *reader* of
# the escape convention, so agreement between them is meaningful in the one
# direction that counts: it shows the escaping is reversible and total. Ground
# truth for the real tokenizer's behaviour stays the compiled C harness noted
# further down this file — two agreeing Python functions could share a wrong
# assumption, and this project has been bitten by exactly that.


def _unescape(escaped: str) -> str:
    """Undo a backslash escape, the way `av_get_token` consumes one."""
    out: list[str] = []
    pending = False
    for ch in escaped:
        if pending:
            out.append(ch)
            pending = False
        elif ch == "\\":
            pending = True
        else:
            out.append(ch)
    assert not pending, "trailing lone backslash — the escape is not self-terminating"
    return "".join(out)


def _unescaped_specials(escaped: str) -> list[str]:
    """Every tokenizer-special character NOT protected by a backslash."""
    found: list[str] = []
    pending = False
    for ch in escaped:
        if pending:
            pending = False
            continue
        if ch == "\\":
            pending = True
            continue
        if ch in ":='":
            found.append(ch)
    return found


@settings(max_examples=400, suppress_health_check=[HealthCheck.too_slow])
@given(st.text(max_size=200))
def test_no_metadata_value_can_emit_an_unescaped_separator(value: str) -> None:
    """**The injection property.** Holds for any text, not just our examples."""
    escaped = _escape_meta_value(value)
    assert _unescaped_specials(escaped) == [], (
        f"{value!r} escaped to {escaped!r}, which leaves an unprotected "
        f"separator — this value could close its own tag and open another"
    )


@settings(max_examples=400, suppress_health_check=[HealthCheck.too_slow])
@given(st.text(max_size=200))
def test_escaping_is_lossless(value: str) -> None:
    """Reversible and total: the tag written is the title we were given.

    The companion to the property above. An escaper could satisfy "no unescaped
    separators" by DELETING them, which would silently truncate titles — so
    round-tripping is asserted too, and neither test alone is sufficient.
    """
    assert _unescape(_escape_meta_value(value)) == value


@given(
    st.text(alphabet=":='\\", min_size=1, max_size=40),
)
def test_the_property_is_not_vacuous_on_adversarial_input(value: str) -> None:
    """Floor. A string made ONLY of separators is the hostile case.

    Without this, the two properties above are dominated by ordinary text where
    the escaper has nothing to do, and a broken escaper would still mostly pass.
    """
    escaped = _escape_meta_value(value)
    assert _unescaped_specials(escaped) == [], escaped
    assert _unescape(escaped) == value
    # Every character in the input is special, so every one must be escaped:
    # the output is exactly twice as long. This is what proves the test is
    # exercising the escape path rather than a no-op.
    assert len(escaped) == 2 * len(value), (
        f"{value!r} -> {escaped!r}: not every special character was escaped"
    )


def test_metadata_args_skip_empty_fields() -> None:
    # Single disc + no genre → only the album title; no disc=/genre= noise.
    args = _metadata_args(RipMetadata(album_title="X"), release_id="")
    assert args == ["-a", "album=X"]
    assert _metadata_args(None, release_id="") == []
    # A track with no title/artist/isrc contributes no -t at all.
    args = _metadata_args(RipMetadata(tracks=(TrackTag(3),)), release_id="")
    assert args == []


def test_metadata_args_include_catalog_barcode_and_label() -> None:
    # Release identifiers ride the -a album tag list as Picard-style Vorbis keys.
    args = _metadata_args(
        RipMetadata(
            catalog_number="SHVL 804", barcode="5099902987682", label="Harvest"
        ),
        release_id="",
    )
    album_arg = args[args.index("-a") + 1]
    assert "catalognumber=SHVL 804" in album_arg
    assert "barcode=5099902987682" in album_arg
    assert "label=Harvest" in album_arg
    # Absent identifiers add nothing.
    empty = _metadata_args(RipMetadata(album_title="X"), release_id="")
    assert "catalognumber" not in empty[1]
    assert "barcode" not in empty[1]
    assert "label" not in empty[1]


# --- %-token template → cyanrip scheme --------------------------------------


def test_scheme_translates_default_known_template() -> None:
    assert (
        scheme_from_template("%t - %n - %d - %A - %y")
        == "{track} - {title} - {album} - {album_artist} - {date}"
    )


def test_scheme_keeps_literals_and_unknown_tokens() -> None:
    # The unknown-disc template is all literals + %t; literals pass through.
    assert (
        scheme_from_template("Unknown Artist/Unknown Album/%t - Track %t")
        == "Unknown Artist/Unknown Album/{track} - Track {track}"
    )
    # An unmapped token stays visible rather than vanishing.
    assert scheme_from_template("%X - %n") == "%X - {title}"
    # A trailing lone % can't form a token; kept as-is.
    assert scheme_from_template("100%") == "100%"


def test_scheme_neutralizes_literal_braces() -> None:
    # {…} is cyanrip's substitution syntax — stray braces in a user template
    # must not be parsed as (missing) tag keys.
    assert scheme_from_template("{weird} %n") == "(weird) {title}"


def test_scheme_expands_year_only_token_to_literal() -> None:
    # %Y has no cyanrip equivalent, so it's substituted with the literal year
    # here (cyanrip only ever sees "1995", never "%Y").
    assert scheme_from_template("%d (%Y)", year="1995") == "{album} (1995)"
    # Empty year → the token drops out (dateless disc).
    assert scheme_from_template("%d (%Y)", year="") == "{album} ()"
    # A %%Y escape is a literal percent + "Y": "%%" collapses to a single "%"
    # (matching naming.render_preview and %-template semantics) and the year is NOT
    # spliced in mid-escape (why we scan rather than str.replace). Previously this
    # returned "%%Y" — two percents — so the real filename disagreed with the
    # preview, which shows "%Y".
    assert scheme_from_template("%%Y", year="1995") == "%Y"


def test_scheme_collapses_escaped_percent() -> None:
    # "%%" is the %-template escape for a literal percent; it must become a single "%"
    # (cyanrip treats "%" as an ordinary character), so the filename matches what
    # naming.render_preview shows the user. A "%%" before a token letter is a
    # literal percent + that letter, NOT the token: "%%A" is "%A", not the album
    # artist.
    assert scheme_from_template("%%") == "%"
    assert scheme_from_template("100%%") == "100%"
    assert scheme_from_template("%%A") == "%A"
    assert scheme_from_template("%%n - %n") == "%n - {title}"


# --- scheme_from_template: the properties, not the examples ------------------
#
# The examples above pin one shape each. The translator sits on the argv path
# (`-D`/`-F`) and reads a Settings value the user types, so the properties below
# hold it to its documented contract over the whole input space:
#
#  1. **Brace discipline.** Every `{` or `}` in the output is part of one of OUR
#     `{key}` substitutions — never a stray. cyanrip parses `{…}` as its own
#     syntax and refuses the whole scheme on an unterminated one
#     (`cyanrip@f8ebf48:src/naming.c:213-216`, *"Invalid scheme syntax,
#     unterminated "{"!"*), so a stray brace is a rip that fails at start.
#  2. **Composition.** A template built from pieces translates piece by piece:
#     a literal, a known token, a `%%` escape, `%Y`, and an unknown `%x` each
#     mean one thing and never bleed into their neighbours. The oracle is the
#     documented meaning of each piece, not a second scanner.
#  3. **The validator and the translator agree about "known".** A token the
#     Settings validator accepts without a warning is one this translator turns
#     into something cyanrip understands — never a `%x` left in the filename.

#: One of our own substitutions, as it appears in the scheme.
_OUR_SUBSTITUTION: re.Pattern[str] = re.compile(
    "|".join(re.escape(value) for value in sorted(_TOKEN_MAP.values()))
)

#: The token letters `scheme_from_template` gives a meaning to. `N` and `M`
#: joined on 2026-09-26 (D18): this set lagged the change by one commit, so the
#: property below drew `%M` as an "unknown" token and expected it kept, and CI's
#: draw found it where the local one had not.
_MEANINGFUL_LETTERS: frozenset[str] = frozenset(
    {key[1] for key in _TOKEN_MAP} | {"Y", "N", "M", "%"}
)


def test_an_unknown_token_does_not_smuggle_a_brace_to_cyanrip() -> None:
    """Regression (found by the property below, 2026-09-25).

    "%{" is not one of our tokens, so it took the *unknown token — kept* path,
    which appended both characters verbatim. The template's own braces were
    flattened, the one behind a ``%`` was not, and ``%{album}`` became
    ``%{album)``: an unterminated brace cyanrip refuses the whole scheme over. The
    Settings validator only *warns* about an unknown code, so the template saved.
    """
    assert scheme_from_template("%{album}") == "%(album)"
    assert scheme_from_template("%{a%}") == "%(a%)"
    assert scheme_from_template("100%}") == "100%)"


def _stray_braces(scheme: str) -> str:
    """The braces left once every one of our ``{key}`` substitutions is removed."""
    return "".join(ch for ch in _OUR_SUBSTITUTION.sub("", scheme) if ch in "{}")


# A dense alphabet, so a draw lands on "%{" / "%}" / "{…}" constantly rather than
# once in a thousand runs of full-range text. The two `@example`s are the shapes
# that found the defect: "%{" is not a token, and it was kept VERBATIM — brace
# included — so `%{album}` reached cyanrip as `%{album)`, an unterminated brace.
@example("%{album}")
@example("%{a%}")
@settings(max_examples=300, deadline=None)
@given(st.text(alphabet="%{}AadntYNz/ -", max_size=40))
def test_the_scheme_never_carries_a_stray_brace(template: str) -> None:
    scheme = scheme_from_template(template, year="1995")
    assert _stray_braces(scheme) == "", (
        f"{template!r} → {scheme!r}: a brace that is not one of our {{key}} "
        "substitutions reaches cyanrip as its own scheme syntax"
    )


@settings(max_examples=200, deadline=None)
@given(st.text(max_size=80))
def test_the_scheme_never_carries_a_stray_brace_on_any_text(template: str) -> None:
    """The same invariant over full-range text, for breadth."""
    assert _stray_braces(scheme_from_template(template, year="1995")) == ""


def _literal_piece() -> st.SearchStrategy[tuple[str, str]]:
    """A run of text with no ``%`` in it: braces flatten, everything else stays."""
    text = st.one_of(
        st.text(alphabet=st.characters(blacklist_characters="%"), max_size=6),
        st.sampled_from(["{", "}", "{title}", "/", " - ", "(", "Disc 1"]),
    )
    return text.map(lambda s: (s, s.replace("{", "(").replace("}", ")")))


def _token_piece(
    year: str, disc: str, discs: str
) -> st.SearchStrategy[tuple[str, str]]:
    """One ``%``-sequence and what it is documented to become."""
    known = st.sampled_from(sorted(_TOKEN_MAP)).map(lambda t: (t, _TOKEN_MAP[t]))
    escape = st.just(("%%", "%"))
    year_token = st.just(("%Y", year))
    disc_token = st.sampled_from([("%N", disc), ("%M", discs)])
    # An unknown token is kept so a typo stays visible — but a brace in it is
    # still a brace, and flattens like any other literal one.
    unknown_char = st.one_of(
        st.characters(blacklist_characters="".join(_MEANINGFUL_LETTERS)),
        st.sampled_from(["{", "}"]),
    )
    unknown = unknown_char.map(
        lambda c: ("%" + c, "%" + c.replace("{", "(").replace("}", ")"))
    )
    return st.one_of(known, escape, year_token, disc_token, unknown)


@st.composite
def _template_with_meaning(draw: st.DrawFn) -> tuple[str, str, str, str, str]:
    """``(template, year, disc, discs, expected scheme)``, from pieces of known meaning."""
    year = draw(st.sampled_from(["", "1995", "2020"]))
    # "" is the unusable-position case: the codes drop out, as %Y does undated.
    disc, discs = draw(st.sampled_from([("", ""), ("1", "1"), ("2", "3")]))
    pieces = draw(
        st.lists(
            st.one_of(_literal_piece(), _token_piece(year, disc, discs)),
            max_size=12,
        )
    )
    # A lone "%" can only be a literal at the very END — anywhere else it would
    # pair with the next character and become a token.
    if draw(st.booleans()):
        pieces.append(("%", "%"))
    template = "".join(source for source, _ in pieces)
    expected = "".join(meaning for _, meaning in pieces)
    return template, year, disc, discs, expected


# The first `@example` is the draw CI's py3.11/3.13/3.14 legs found on
# 2026-09-26 (`%M` expected kept as unknown); pinned so it runs every time
# rather than whenever the random draw happens to land on it.
@example(("%M", "", "", "", ""))
@example(("%N/%M - %n", "", "2", "3", "2/3 - {title}"))
@settings(max_examples=300, deadline=None)
@given(_template_with_meaning())
def test_the_scheme_translates_a_template_piece_by_piece(
    case: tuple[str, str, str, str, str],
) -> None:
    template, year, disc, discs, expected = case
    assert scheme_from_template(template, year=year, disc=disc, discs=discs) == expected


@settings(max_examples=200, deadline=None)
@given(
    st.lists(
        st.one_of(
            st.sampled_from(sorted(f"%{letter}" for letter in _KNOWN_TEMPLATE_TOKENS)),
            st.text(alphabet=st.characters(blacklist_characters="%"), max_size=6),
        ),
        min_size=1,
        max_size=10,
    ).map("".join)
)
def test_every_token_the_validator_accepts_is_translated(template: str) -> None:
    """A template the Settings validator passes without an *unknown code* warning
    must reach cyanrip with no ``%`` left in it — a leftover ``%d`` is written into
    the folder name literally, because cyanrip treats ``%`` as an ordinary
    character."""
    assert not _unknown_tokens(template), "floor: the draw must be all-known"
    assert "%" not in scheme_from_template(template, year="1995")


def test_rip_argv_preexpands_year_only_token_from_release_date() -> None:
    # A %Y in the template is expanded to the 4-char year taken from the fetched
    # release date, BEFORE the template is handed to cyanrip (which has no
    # year-only token). Here the date is a full "YYYY-MM-DD".
    meta = RipMetadata(
        album_artist="Nirvana", album_title="Nevermind", year="1991-09-24"
    )
    argv = _impl()._build_rip_argv(
        "/dev/sr0",
        unknown=False,
        cover_art="embed",
        max_retries=5,
        read_offset_override=None,
        track_template="%A/%d (%Y)/%t - %n",
        metadata=meta,
    )
    assert argv[argv.index("-D") + 1] == "{album_artist}/{album} (1991)"
    assert "%Y" not in " ".join(argv)


def test_rip_argv_year_only_token_empty_without_metadata() -> None:
    # No metadata / no year → %Y vanishes (same as cyanrip's own {date} on a
    # dateless disc); it must never leak the literal "%Y" into the folder name.
    argv = _impl()._build_rip_argv(
        "/dev/sr0",
        unknown=True,
        cover_art="",
        max_retries=5,
        read_offset_override=None,
        track_template="%A/%d (%Y)/%t - %n",
        metadata=None,
    )
    assert argv[argv.index("-D") + 1] == "{album_artist}/{album} ()"
    assert "%Y" not in " ".join(argv)


# --- drive scan -----------------------------------------------------------


def test_list_drives_scans_dev_and_sysfs(tmp_path: Path) -> None:
    dev = tmp_path / "dev"
    dev.mkdir()
    (dev / "sr0").write_bytes(b"")
    (dev / "sda").write_bytes(b"")  # not optical — must be ignored
    sysblk = tmp_path / "sys-block"
    info = sysblk / "sr0" / "device"
    info.mkdir(parents=True)
    (info / "vendor").write_text("PIONEER\n")
    (info / "model").write_text("BD-RW   BDR-209D\n")
    (info / "rev").write_text("1.51\n")

    impl = CyanripImpl(dev_root=dev, sys_block=sysblk)
    drives = impl.list_drives()

    assert len(drives) == 1
    d = drives[0]
    assert d.device == str(dev / "sr0")
    assert d.vendor == "PIONEER"
    assert d.model == "BD-RW   BDR-209D"
    assert d.release == "1.51"


def test_list_drives_empty_when_no_optical(tmp_path: Path) -> None:
    dev = tmp_path / "dev"
    dev.mkdir()
    impl = CyanripImpl(dev_root=dev, sys_block=tmp_path / "sys")
    assert impl.list_drives() == []


def test_list_drives_tolerates_missing_sysfs(tmp_path: Path) -> None:
    dev = tmp_path / "dev"
    dev.mkdir()
    (dev / "sr0").write_bytes(b"")
    impl = CyanripImpl(dev_root=dev, sys_block=tmp_path / "nope")
    drives = impl.list_drives()
    assert len(drives) == 1
    assert drives[0].vendor == ""  # sysfs absent → blank, no crash


def test_list_drives_degrades_on_oserror(monkeypatch: pytest.MonkeyPatch) -> None:
    """Scanning /dev can raise OSError (e.g. a permission/IO error); the scan
    must degrade to an empty list, never propagate."""
    impl = CyanripImpl(dev_root=Path("/dev"))

    def boom(self: Path, pattern: str):
        raise OSError("I/O error")

    monkeypatch.setattr(type(impl._dev_root), "glob", boom)
    assert impl.list_drives() == []


# --- disc_info (runs `cyanrip -I -N` and parses the report) ---------------


def test_disc_info_runs_info_only_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """disc_info must use info-only mode (-I) with MusicBrainz disabled (-N)
    — identification is local; the GUI does its own MB lookup — and pass the
    selected device."""
    # cyanrip's `_run` delegates to the shared run_capture in rip_backend, so
    # the subprocess.run patch targets that module (see _patch_run).
    import platterpus.adapters.rip_backend as mod

    seen: list[list[str]] = []

    def fake_run(argv, **kwargs):
        seen.append(argv)
        return SimpleNamespace(
            returncode=0,
            stdout=(
                "Disc tracks:    16\n"
                "DiscID:         xA2hjkk0Jl0gKKtIdYuTje4JTXY-\n"
                "CDDB ID:        c50a780f\n"
            ),
            stderr="",
        )

    monkeypatch.setattr(mod.INFO_PROBE, "run", fake_run)
    info = _impl().disc_info("/dev/sr0")

    argv = seen[0]
    assert "-I" in argv and "-N" in argv
    assert argv[argv.index("-d") + 1] == "/dev/sr0"
    assert info.musicbrainz_disc_id == "xA2hjkk0Jl0gKKtIdYuTje4JTXY-"
    assert info.cddb_disc_id == "c50a780f"
    assert info.num_tracks == 16


def test_disc_info_error_output_degrades_to_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from platterpus.parsers.cd_info import DiscInfo

    _patch_run(monkeypatch, stdout="Unable to read disc TOC!\n")
    assert _impl().disc_info("/dev/sr0") == DiscInfo()


def test_disc_info_raises_when_binary_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_run(monkeypatch, raises=FileNotFoundError("cyanrip"))
    with pytest.raises(RipError, match="not found"):
        _impl().disc_info("/dev/sr0")


# --- version / find_offset (subprocess stubbed) ---------------------------


def test_version_returns_output(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_run(monkeypatch, stdout="cyanrip 0.9.3.1\n")
    assert _impl().version() == "cyanrip 0.9.3.1"


def test_does_not_self_verify_encode() -> None:
    # cyanrip (FFmpeg) has no decode-verify pass, so the GUI runs a post-rip
    # check; it inherits the ABC default.
    assert _impl().self_verifies_encode() is False


def test_native_output_formats_includes_wav_and_mp3() -> None:
    # cyanrip CAN emit these natively via `-o`. This stays a reserved capability
    # seam (KDD-22) — the shipped feature transcodes from FLAC for both backends.
    fmts = _impl().native_output_formats()
    assert {"flac", "wav", "mp3", "wavpack"} <= fmts


# --- cyanrip -f in Set up drive (TASKS R150, PLANNING KDD-50) --------------------

#: cyanrip's own lines, as `cyanrip@52bde2d:src/cyanrip_main.c` prints them.
_FOUND_14 = (
    "Searching for drive offset, enabling AccuRip and disabling MusicBrainz\n"
    "Offset of +667 found in track 1, trying to confirm with another track\n"
    "Offset of +667 confirmed (confidence: 2) in track 2, trying to confirm with "
    "another track\n"
    "Drive offset of +667 found (confidence: 14)!\n"
)


def _patch_offset_run(monkeypatch: pytest.MonkeyPatch, stdout: str) -> list[list[str]]:
    """Stub the offset search's own slot; return the argv each run was given."""
    import platterpus.adapters.rip_backend as mod

    seen: list[list[str]] = []

    def fake_run(argv, **kwargs):  # type: ignore[no-untyped-def]
        seen.append(list(argv))
        return SimpleNamespace(returncode=0, stdout=stdout, stderr="")

    monkeypatch.setattr(mod.OFFSET_SEARCH_PROBE, "run", fake_run)
    return seen


def test_find_offset_returns_a_finished_search_two_tracks_agreed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = _patch_offset_run(monkeypatch, _FOUND_14)
    impl = _impl()
    assert impl.find_offset("/dev/sr0") == 667
    assert impl.offset_search_detail() == "14 of this disc's tracks agreed"
    # In its own killable slot, with -N (Critical rule #5) and the device.
    assert seen and seen[0][-4:] == ["-N", "-d", "/dev/sr0", "-f"]


@pytest.mark.parametrize(
    ("stdout", "said"),
    [
        # Found once, never confirmed: not saved (KDD-50).
        ("Drive offset of +667 found (confidence: 1)!\n", "only one track"),
        ("No track had AccuRip entry, cannot find offset!\n", "not in AccurateRip"),
        (
            "Offset of +667 found in track 1\nStopping, offset finding incomplete!\n"
            "Drive offset of +667 found (confidence: 1)!\n",
            "stopped",
        ),
        # REGRESSION for the bug that removed -f in 2026-07: working text with no
        # summary, or help text, must never come back as a number (it read 0).
        ("Offset of +0 found in track 1\n", "did not finish"),
        ("usage: cyanrip [options] -f  find drive offset\n", "did not finish"),
        ("Drive offset of +9999 found (confidence: 5)!\n", "outside the range"),
    ],
)
def test_find_offset_refuses_what_it_should_not_save(
    monkeypatch: pytest.MonkeyPatch, stdout: str, said: str
) -> None:
    _patch_offset_run(monkeypatch, stdout)
    with pytest.raises(RipError, match=said):
        _impl().find_offset("/dev/sr0")


def test_cancel_setup_stops_the_offset_search(monkeypatch: pytest.MonkeyPatch) -> None:
    import platterpus.adapters.rip_backend as mod
    from platterpus.adapters import cache_probe

    stopped: list[str] = []
    monkeypatch.setattr(mod.OFFSET_SEARCH_PROBE, "cancel", lambda: stopped.append("f"))
    monkeypatch.setattr(cache_probe, "cancel_active_probe", lambda: stopped.append("A"))
    _impl().cancel_setup()
    assert sorted(stopped) == ["A", "f"]


def test_run_raises_when_binary_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_run(monkeypatch, raises=FileNotFoundError("cyanrip"))
    with pytest.raises(RipError, match="not found"):
        _impl().version()


def test_rip_argv_omits_overread_by_default() -> None:
    # Off is the default — matches EAC's baseline "overread: No", which is
    # exactly how the committed 12/14 parity proof matched.
    argv = _impl()._build_rip_argv(
        "/dev/sr0",
        unknown=False,
        cover_art="embed",
        max_retries=5,
        read_offset_override=667,
    )
    assert "-O" not in argv


def test_rip_argv_passes_overread_when_enabled() -> None:
    # Regression for the flag-letter trap (2026-07-21): the docs used to say
    # cyanrip's overread flag is -x, but -x does not exist in cyanrip's getopt
    # (verified against 0.9.3.1 + master) — the real flag is -O. Pin the
    # correct letter so the mix-up can't come back.
    argv = _impl()._build_rip_argv(
        "/dev/sr0",
        unknown=False,
        cover_art="embed",
        max_retries=5,
        read_offset_override=667,
        force_overread=True,
    )
    assert "-O" in argv
    assert "-x" not in argv


def test_cancel_setup_is_overridden_not_inherited_as_a_no_op() -> None:
    """Regression: this backend inherited the ABC's no-op `cancel_setup`.

    `RipBackend.cancel_setup` is a deliberately *concrete* no-op, which is right for
    a backend with nothing to cancel — and a trap for one that spins the disc. This
    backend runs `cd-paranoia -A` with a 600 s ceiling and never overrode it, so
    `DriveSetupWorker.cancel()` reduced to setting a flag that `run()` only reads
    *between* steps. Closing the drive-setup dialog therefore left the drive
    reading, and the physical eject button is ignored while a read holds the device.

    Asserting the method is *overridden* (not merely present) is the whole point: it
    is present either way, so `hasattr` would pass against the bug.
    """
    from platterpus.adapters.rip_backend import RipBackend

    assert (
        CyanripImpl.cancel_setup is not RipBackend.cancel_setup  # type: ignore[comparison-overlap]
    ), (
        "CyanripImpl inherits RipBackend.cancel_setup, which does nothing. This "
        "backend starts a 600 s disc-spinning cd-paranoia probe, so cancellation "
        "must be implemented — override it (delegating to "
        "cache_probe.cancel_active_probe) or the dialog's cancel is a lie."
    )


def test_cancel_setup_reaches_the_cache_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    """And the override is wired to the thing that is actually running."""
    from platterpus.adapters import cache_probe

    calls: list[int] = []
    monkeypatch.setattr(cache_probe, "cancel_active_probe", lambda: calls.append(1))

    CyanripImpl(binary_path="/nonexistent/cyanrip").cancel_setup()

    assert calls == [1], (
        "cancel_setup() did not call cache_probe.cancel_active_probe(), so the "
        "running cd-paranoia is never signalled."
    )


# --- Failure diagnosability (audit, 2026-07-29) ------------------------------


def test_a_failed_disc_probe_raises_instead_of_looking_like_an_unknown_disc(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: the single worst diagnostic hole in the app.

    `_run` discarded the exit code, so a non-zero `cyanrip -I` — permission denied
    on the device, a dead `ripping` container, a broken host export — produced an
    EMPTY `DiscInfo`. That is indistinguishable from a real disc MusicBrainz has
    never seen, so the GUI announced "not in MusicBrainz" and offered an
    unknown-album rip, while the log contained nothing at all. The user is told the
    wrong thing about the wrong subsystem and their bug report has no evidence.
    """
    from types import SimpleNamespace

    import platterpus.adapters.rip_backend as mod

    monkeypatch.setattr(
        mod.INFO_PROBE,
        "run",
        lambda *a, **k: SimpleNamespace(
            returncode=1,
            stdout="",
            stderr="cyanrip: unable to open device: Permission denied\n",
        ),
    )

    with pytest.raises(RipError) as info:
        _impl().disc_info("/dev/sr0")

    # The user-facing message carries cyanrip's OWN words, not a generic failure.
    assert "Permission denied" in str(info.value), (
        f"the error dropped the tool's explanation: {info.value!r}. A message that "
        "does not say what the tool said is barely better than swallowing it."
    )


def test_version_raises_on_a_nonzero_exit_instead_of_returning_a_string(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: the `--doctor` false-PASS on its most important check.

    `version()` used to run `-V` non-strict, so a broken host export (dead
    container, missing podman, unexported binary) came back as an ordinary
    *string* — and `preflight.check_backend_routing` treats a returned string as
    proof the host→Distrobox→cyanrip chain works, printing that string as "the
    version". `--doctor` then exited 0 on an environment that cannot rip. The exit
    code is visible only in here, so the conversion to an error belongs in here.
    """
    from types import SimpleNamespace

    import platterpus.adapters.rip_backend as mod

    monkeypatch.setattr(
        mod.RIPPER_VERSION_PROBE,  # the version probe's own slot
        "run",
        lambda *a, **k: SimpleNamespace(
            returncode=127,
            stdout="",
            stderr="Error: cannot connect to Podman socket\n",
        ),
    )

    with pytest.raises(RipError) as info:
        _impl().version()

    # The doctor surfaces this message verbatim, so it must carry cyanrip's words.
    assert "exit 127" in str(info.value)
    assert "Podman" in str(info.value)


def test_a_failed_probe_logs_the_tools_own_output(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The other half: it must land in the LOG, which is what a bug report carries.

    Uses the version probe, which now also *raises* (see the test above) — the
    logging must happen regardless of what the caller does with the failure, since
    swallowing quietly is the behaviour being fixed.
    """
    from types import SimpleNamespace

    import platterpus.adapters.rip_backend as mod

    monkeypatch.setattr(
        mod.RIPPER_VERSION_PROBE,  # the version probe's own slot
        "run",
        lambda *a, **k: SimpleNamespace(
            returncode=127, stdout="", stderr="cannot connect to Podman\n"
        ),
    )

    with caplog.at_level("WARNING"), pytest.raises(RipError):
        _impl().version()

    messages = " ".join(r.getMessage() for r in caplog.records)
    assert "cannot connect to Podman" in messages, (
        "a non-zero cyanrip exit left nothing in the log. The convention is to "
        f"capture a dependency's output and log it. Records were: {messages!r}"
    )
    assert "exited 127" in messages


# --- Metadata that becomes a path segment (audit, 2026-07-31) ----------------
#
# cyanrip substitutes the album artist / album title / track title / track artist
# into the naming schemes we hand it as `-D`/`-F`, so each becomes one folder or
# file name. It maps the path-ILLEGAL characters inside a value ("/" → "∕",
# ":" → "∶", docs/dependency-contracts.md) but nothing maps "." and "..", the two
# segments POSIX reserves for *this* and *the parent* directory — so an album
# titled ".." made `-D` resolve ABOVE the output directory and the rip landed
# outside the folder the user chose. Identical to the `%Y` escape fixed on
# 2026-07-28, which was only ever closed for the one token Platterpus substitutes
# itself. `main_window_helpers.safe_path_segment` refuses ".."/"." for the
# unknown-album path; the ordinary known-disc path had no such guard.


@pytest.mark.parametrize(
    "meta",
    [
        RipMetadata(album_artist="..", album_title="Album"),
        RipMetadata(album_artist="Artist", album_title=".."),
        RipMetadata(album_artist="Artist", album_title="."),
        RipMetadata(album_artist="Artist", album_title=" .. "),
        RipMetadata(album_title="Album", tracks=(TrackTag(1, ".."),)),
        RipMetadata(album_title="Album", tracks=(TrackTag(1, "T", ".."),)),
    ],
)
def test_path_reference_metadata_refuses_to_build_argv(meta: RipMetadata) -> None:
    """The rip fails LOUDLY rather than writing outside the output directory —
    matching the documented contract that an unusable name is never silent."""
    with pytest.raises(RipError) as excinfo:
        _metadata_args(meta, release_id="")
    assert "outside your output directory" in str(excinfo.value)


def test_path_reference_metadata_is_refused_by_the_full_argv_builder() -> None:
    """The guard has to sit on the real rip path, not just the helper — a check
    that only the helper's own test reaches is not protecting the rip."""
    with pytest.raises(RipError):
        _impl()._build_rip_argv(
            "/dev/sr0",
            unknown=False,
            cover_art="embed",
            max_retries=5,
            read_offset_override=None,
            track_template="%A/%d/%t - %n",
            metadata=RipMetadata(album_artist="A", album_title=".."),
        )


def test_a_nul_in_metadata_is_refused_before_subprocess_sees_it() -> None:
    """`subprocess` raises ValueError on an embedded NUL, which would surface as
    a crash mid-rip instead of a message. Refuse it at the boundary."""
    with pytest.raises(RipError) as excinfo:
        _metadata_args(RipMetadata(album_title="Ab\x00cd"), release_id="")
    assert "illegal character" in str(excinfo.value)


@pytest.mark.parametrize(
    "title",
    ["...", "..and Justice for All", "Vol. 2.", ".hidden", "Every Breath You Take"],
)
def test_ordinary_titles_still_build_argv(title: str) -> None:
    """The guard must not become a general-purpose sanitiser — cyanrip owns
    naming (Critical rule #3), and these are all ordinary Linux directory names."""
    args = _metadata_args(RipMetadata(album_title=title), release_id="")
    assert any(title in a for a in args)


# --- The disc position: `-c`, not an `-a disc=` tag ---------------------------
#
# Found by comparing our FLAC tags against an EAC baseline on real hardware
# (2026-08-02). We folded the disc position into the album tag string as
# `disc=2/3`; cyanrip passes an `-a` value through verbatim and ffmpeg's
# Vorbis-comment writer maps the key `disc` to `DISCNUMBER`, so the file carried
# the single tag `DISCNUMBER=2/3` — the ID3 convention, not the Vorbis one — and
# `totaldiscs` was lost outright.
#
# cyanrip already has the right seam: `-c disc/totaldiscs` parses the slash and
# sets two separate integer keys (`cyanrip_main.c`:
# `av_dict_set_int(&ctx->meta, "disc", discnumber, 0)` / `… "totaldiscs" …`).


def _argv_with(**meta_kw: object) -> list[str]:
    return _impl()._build_rip_argv(
        "/dev/sr0",
        unknown=False,
        cover_art="",
        max_retries=5,
        read_offset_override=None,
        track_template="%d/%t - %n",
        metadata=RipMetadata(album_title="X", **meta_kw),  # type: ignore[arg-type]
    )


def test_a_multi_disc_release_passes_the_disc_position_via_c() -> None:
    argv = _argv_with(disc_number=2, total_discs=3)
    assert argv[argv.index("-c") + 1] == "2/3"
    # ...and NOT as a tag, which is what produced DISCNUMBER=2/3.
    assert "disc=" not in argv[argv.index("-a") + 1]


def test_a_single_disc_release_still_gets_a_disc_number() -> None:
    """EAC and Picard both write DISCNUMBER/TOTALDISCS on a one-disc album, so a
    library tagged by Platterpus should not have the field appear only on box
    sets. cyanrip's name schemes are guarded on `totaldiscs > 1`, so this changes
    no filenames."""
    assert (
        _argv_with(disc_number=1, total_discs=1)[
            _argv_with(disc_number=1, total_discs=1).index("-c") + 1
        ]
        == "1/1"
    )


@pytest.mark.parametrize(
    ("number", "total"),
    [
        (0, 1),  # cyanrip: "Invalid discnumber 0" → return 1
        (-1, 2),
        (1, 0),  # cyanrip: "Invalid totaldiscs 0" → return 1
        (3, 2),  # cyanrip: "discnumber 3 is larger than totaldiscs 2" → return 1
        (1, -5),
    ],
)
def test_an_out_of_range_disc_position_is_dropped_not_passed(
    number: int, total: int
) -> None:
    """cyanrip REFUSES THE WHOLE RIP on a bad `-c`, before reading a sector —
    the same defect shape as the `-t 17=` on a 16-track disc that killed a real
    rip in two seconds. These numbers come from a metadata service, i.e. from
    something other than the disc in the drive, which is exactly the category
    CLAUDE.md requires be range-checked at the argv chokepoint.

    Losing a disc tag is survivable. Losing the rip is not.
    """
    argv = _argv_with(disc_number=number, total_discs=total)
    assert "-c" not in argv


def test_a_dropped_disc_position_is_logged_so_it_is_diagnosable(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Silently dropping it would leave a mysteriously untagged rip with nothing
    in the log to explain why."""
    import logging

    with caplog.at_level(logging.WARNING):
        _argv_with(disc_number=5, total_discs=2)
    assert any("-c" in r.message for r in caplog.records)


# --- --consumer reaches the ripper (round 7 lap 23) ------------------------


def test_rip_actually_sends_consumer_to_a_build_that_accepts_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """**REGRESSION. `--consumer` was never sent, on any build, ever.**

    `_build_rip_argv` gates the flag on `consumer_tag_for_build(ripper_build_tag)`, and
    that parameter defaults to `""` so an unknown build gets no capability-gated flags.
    Its own comment said defaulting to empty *"is what makes the safe behaviour the
    default rather than something a caller must remember"* — and **no caller remembered.**
    The safe default became the only behaviour, so a fully-built and fully-tested
    capability (`accepts_consumer_flag`, the build allowlist,
    `assert_consumer_tag_is_sane`) hung off a value nothing supplied.

    **Why no existing test caught it:** every one of them called `_build_rip_argv`
    *directly* and passed a tag, so they measured the gate and never the wiring. That is
    the `RipHandle.cancel` shape from CLAUDE.md rule 9 — a working mechanism reachable
    from nowhere — and the reason this test drives the real `rip()` entry point instead.
    Found in a rig artifact: every log said `Consumer: not identified (no --consumer
    given)`.

    Asserted in **both** directions below, because "the flag appears" alone would also
    pass if we sent it unconditionally, which is the failure the gate exists to prevent.
    """
    from platterpus.adapters import cyanrip_backend as mod

    captured: list[list[str]] = []

    class _FakeProc:
        args: list[str] = []
        stdout = None
        stderr = None
        returncode = 0

        def poll(self) -> int:
            return 0

        def wait(self, timeout: float | None = None) -> int:
            return 0

    def fake_popen(argv, *a, **kw):  # type: ignore[no-untyped-def]
        captured.append(list(argv))
        proc = _FakeProc()
        proc.args = list(argv)
        return proc

    monkeypatch.setattr(mod.subprocess, "Popen", fake_popen)

    def _rip_once(banner: str) -> list[str]:
        captured.clear()
        impl = _impl()
        monkeypatch.setattr(impl, "version", lambda: banner)
        impl.rip(
            drive="/dev/sr0",
            release_id="",
            output_dir=tmp_path,
            track_template="{track} - {title}",
            disc_template="",
        )
        assert captured, "rip() did not spawn anything"
        return captured[-1]

    # 1. A build whose published flag table lists --consumer: the flag is SENT.
    supported = _rip_once(
        "cyanrip 0.9.4-rc1+platterpus.5-beta.2 (platterpus-fork-gc5fb909)"
    )
    assert "--consumer" in supported, (
        "rip() did not send --consumer to a build that accepts it — the "
        "ripper_build_tag wiring is gone again, and every rip will log "
        f"'Consumer: not identified'. argv: {supported}"
    )
    assert supported[supported.index("--consumer") + 1] == mod.consumer_tag()

    # 2. An unknown build: the flag is WITHHELD. Without this the test would pass
    #    against a version that sends --consumer unconditionally, which would abort
    #    every rip on a build that does not know the flag (the -V failure, inverted).
    unknown = _rip_once("cyanrip 0.9.3")
    assert "--consumer" not in unknown, (
        f"--consumer was sent to an unrecognised build: {unknown}"
    )


# --------------------------------------------------------------------------
# RANGE at the argv chokepoint, not only at the Settings boundary.
#
# Found 2026-08-06 by `scripts/probe_argv_surface.py` — the black-box self-probe
# `docs/seam-rules.md` S-9 asks each side to run against its OWN surface. It
# measured six out-of-range values reaching the argv, every one of them outside
# the range the Settings dialog enforces, and every one reachable because the
# range was checked at the Settings boundary and NOWHERE ELSE. A hand-edited
# `config.toml` skips Settings entirely.
#
# CLAUDE.md states it directly: range "must be enforced by code at the argv
# chokepoint — not merely stated here", and "a GUI widget's own constraint (a
# QSpinBox range) is a *convenience*, not the validation".
# --------------------------------------------------------------------------


def test_the_chokepoint_refuses_an_out_of_range_numeric_argument() -> None:
    """Each refusal must NAME the flag, the value and the range (S-12).

    A message that says only "invalid argument" is the `generic` grade the seam
    rules call a defect in its own right: a caller cannot recover differently from
    failures it cannot tell apart.
    """
    from platterpus.adapters.cyanrip_backend import assert_numeric_args_in_range

    cases = [
        (["cyanrip", "-N", "-r", "10000"], "-r", "0..100"),
        (["cyanrip", "-N", "-S", "999"], "-S", "0..72"),
        (["cyanrip", "-N", "-Z", "1000"], "-Z", "0..10"),
        (["cyanrip", "-N", "-s", "99999"], "-s", "-5000..5000"),
    ]
    for argv, flag, expected_range in cases:
        with pytest.raises(RipError) as excinfo:
            assert_numeric_args_in_range(argv)
        message = str(excinfo.value)
        assert flag in message, f"the refusal does not name the flag: {message}"
        assert expected_range in message, (
            f"the refusal does not state the range, so a user cannot tell what "
            f"would be acceptable: {message}"
        )


def test_every_in_range_value_is_accepted() -> None:
    """The floor. A guard that refuses everything is not a range check.

    Without this, tightening a bound to a single value would still pass the test
    above — and the rip would be unrunnable.
    """
    from platterpus.adapters.cyanrip_backend import assert_numeric_args_in_range

    accepted = 0
    for argv in (
        ["cyanrip", "-N", "-r", "0"],
        ["cyanrip", "-N", "-r", "100"],
        ["cyanrip", "-N", "-S", "0"],
        ["cyanrip", "-N", "-S", "72"],
        ["cyanrip", "-N", "-Z", "10"],
        ["cyanrip", "-N", "-s", "-5000"],
        ["cyanrip", "-N", "-s", "5000"],
        ["cyanrip", "-N", "-s", "667"],
    ):
        assert_numeric_args_in_range(argv)  # must not raise
        accepted += 1
    assert accepted == 8, "the accept-side cases did not all run"


def test_a_non_integer_argument_is_refused_rather_than_forwarded() -> None:
    """`-r abc` must not become the C program's problem."""
    from platterpus.adapters.cyanrip_backend import assert_numeric_args_in_range

    with pytest.raises(RipError, match="not an integer"):
        assert_numeric_args_in_range(["cyanrip", "-N", "-r", "abc"])


def test_the_range_map_reuses_the_settings_bounds_rather_than_copying_them() -> None:
    """One source of truth, or the dialog and the argv can disagree.

    Asserts the *values* agree, so a future edit to either side that forgets the
    other fails here rather than shipping two different definitions of acceptable.
    """
    from platterpus import settings_validation as sv
    from platterpus.adapters.cyanrip_backend import _load_arg_ranges

    ranges = _load_arg_ranges()
    assert ranges["-r"][:2] == (sv.MAX_RETRIES_MIN, sv.MAX_RETRIES_MAX)
    assert ranges["-S"][:2] == (sv.READ_SPEED_MIN, sv.READ_SPEED_MAX)
    assert ranges["-Z"][:2] == (sv.SECURE_REREP_MIN, sv.SECURE_REREP_MAX)
    assert ranges["-s"][:2] == (sv.OFFSET_MIN, sv.OFFSET_MAX)
    assert len(ranges) >= 4, "the range map is smaller than the flags it must cover"


def test_a_negative_is_refused_rather_than_silently_treated_as_auto() -> None:
    """`0` means auto; a negative meant nothing and emitted no flag at all.

    The silent drop is the defect: a caller that computed a negative got a default
    that looked deliberate and never learned otherwise.
    """
    for kwargs in ({"read_speed": -1}, {"secure_rerip_matches": -1}):
        with pytest.raises(RipError, match="not 'auto'"):
            _impl()._build_rip_argv(
                "/dev/sr0",
                unknown=False,
                cover_art="",
                max_retries=5,
                read_offset_override=667,
                track_template="%d/%t - %n",
                metadata=RipMetadata(album_title="X"),
                **kwargs,  # type: ignore[arg-type]
            )


def test_the_self_probe_reports_no_silently_dropped_values() -> None:
    """The black-box probe is a GATE, not a report someone might read.

    S-11: every row in the seam table is backed by a test in its owner's suite.
    This runs the real probe and fails if any non-zero value a caller set vanishes
    without a refusal — which is the exact finding that produced this whole batch.
    """
    import importlib.util

    script = _REPO_ROOT / "scripts" / "probe_argv_surface.py"
    spec = importlib.util.spec_from_file_location("probe_argv_surface", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)

    probes = module.probe_all()
    assert len(probes) >= 20, (
        f"only {len(probes)} probes ran; the grid is not exercising the surface"
    )
    findings = [p for p in probes if p.is_finding]
    assert not findings, "values silently dropped from the argv: " + ", ".join(
        f"{p.parameter}={p.value}" for p in findings
    )
    # A probe run where NOTHING is ever refused would mean the range guard is gone.
    refused = [p for p in probes if p.outcome == "raised"]
    assert len(refused) >= 4, (
        f"only {len(refused)} probe(s) were refused — the range guard at the argv "
        "chokepoint is not firing, so out-of-range values reach the ripper again"
    )

    # THE SHAPE AXIS, with its own floor. Added round 7 lap 33 after the cyanrip
    # fork pointed out (their §C) that a grid feeding only well-formed values has
    # the same blind spot as a type signature — theirs found four segfaults the
    # first time they added this axis. A floor is required because the axis is
    # young: a future edit that dropped `_SHAPE_GRID` would leave every assertion
    # above passing.
    shape = [p for p in probes if p.axis == "shape"]
    assert len(shape) >= 10, (
        f"only {len(shape)} malformed-shape probe(s) ran; the shape axis has been "
        "removed or gutted, and the range assertions above cannot see that"
    )
    shape_findings = [p for p in shape if p.is_finding]
    assert not shape_findings, "values that did not survive the blob round trip: " + (
        ", ".join(f"{p.parameter}={p.value} ({p.detail})" for p in shape_findings)
    )
    # And the classes must ACCOUNT for every row. Our own first version reported
    # "4 round-tripped, 0 mangled, 0 wrongly refused" out of 12 and called it zero
    # findings — 4+0+0 != 12, and the missing eight were the whole defect.
    named = {"emitted", "mangled", "wrongly-refused", "dropped"}
    unaccounted = [p for p in shape if p.outcome not in named]
    assert not unaccounted, (
        "shape probes landed in an outcome class nothing counts: "
        + ", ".join(sorted({p.outcome for p in unaccounted}))
    )


# --- The -a / -t blob shape guard --------------------------------------------
#
# These pin the OUTBOUND half of the seam. The numbers in the docstrings below
# are measured, not reasoned: `scratchpad/escape-harness/harness.c` compiles the
# real `append_missing_keys()` out of cyanrip @ 9048082 (the pin installed on the
# rig) against the real libavutil 58.29.100 and prints what each blob parses to.
# That is why the expectations here are stated as facts about cyanrip rather than
# as our opinion of a format.


def test_the_metadata_blob_we_build_for_a_colon_title_is_accepted() -> None:
    """The real reference disc's title passes the chokepoint.

    This is the case the whole escape change exists for: "Every Breath You Take:
    The Classics". Measured through cyanrip's own parser it comes out as the real
    colon, and it must not be refused here.
    """
    from platterpus.adapters.cyanrip_backend import assert_meta_args_are_parseable

    args = _metadata_args(
        RipMetadata(
            album_title="Every Breath You Take: The Classics",
            album_artist="The Police",
            tracks=[TrackTag(number=1, title="Roxanne", artist="The Police")],
        ),
        release_id="",
    )
    assert "-a" in args and "-t" in args
    blob = args[args.index("-a") + 1]
    # The escape is present and the substitute is not.
    assert "Take\\: The" in blob
    assert "∶" not in blob
    assert_meta_args_are_parseable(["cyanrip", "-N", *args])  # must not raise


def test_an_unescaped_colon_in_a_value_is_refused_it_truncates() -> None:
    """A raw ':' does not fail in cyanrip — it drops the rest of the value.

    Measured against the pinned parser:

        album=Every Breath You Take: The Classics:album_artist=The Police
          -> [album] = [Every Breath You Take]

    " The Classics" is gone, exit code 0, nothing in the log. Silent loss is the
    failure this guard exists to make loud, so the refusal must fire even though
    the blob is, syntactically, something cyanrip will happily accept.
    """
    from platterpus.adapters.cyanrip_backend import assert_meta_args_are_parseable

    argv = [
        "cyanrip",
        "-N",
        "-a",
        "album=Every Breath You Take: The Classics:album_artist=The Police",
    ]
    with pytest.raises(RipError) as excinfo:
        assert_meta_args_are_parseable(argv)
    # The message must name the mechanism, not just say "invalid".
    assert "truncates" in str(excinfo.value)


def test_a_dangling_backslash_is_refused_it_eats_the_separator() -> None:
    """A value ending in one backslash escapes whatever follows it.

    Writing this test corrected my own model of the failure, so the distinction is
    recorded rather than smoothed over: a dangling escape **mid-blob** does not
    surface as a dangling escape at all. It eats the ``:`` and welds two tags into
    one field, which the unescaped-``=`` count catches first — so both refusals
    are asserted here, each with the message that actually fires. A guard whose
    error text you have to guess at is a guard nobody will trust in a bug report.

    The parity count matters because ``a\\\\`` (an escaped backslash) is a
    perfectly good value and ``a\\`` is not — ``endswith("\\\\")`` cannot tell
    them apart.
    """
    from platterpus.adapters.cyanrip_backend import assert_meta_args_are_parseable

    # Mid-blob: the escape consumes the ':' and the two tags merge, so this is
    # reported as a field with two unescaped '='.
    with pytest.raises(RipError, match="unescaped '='"):
        assert_meta_args_are_parseable(
            ["cyanrip", "-N", "-a", "album=Trailing\\:album_artist=X"]
        )
    # End of blob: nothing left to weld to, so the dangling escape is what is seen.
    with pytest.raises(RipError, match="lone backslash"):
        assert_meta_args_are_parseable(
            ["cyanrip", "-N", "-a", "album_artist=X:album=Trailing\\"]
        )
    # Escaped backslash: two of them, structurally fine, in both positions.
    assert_meta_args_are_parseable(
        ["cyanrip", "-N", "-a", "album=Trailing\\\\:album_artist=X"]
    )
    assert_meta_args_are_parseable(
        ["cyanrip", "-N", "-a", "album_artist=X:album=Trailing\\\\"]
    )


def test_a_track_arg_without_the_leading_number_equals_is_refused() -> None:
    """A cyanrip WITHOUT the fork's round-7 fix steps over the '=' of `-t N=`
    without checking one is there.

    `strtol()` then `end += 1` — so `-t 12` moves its pointer one past the NUL
    and parses whatever follows in memory. We can never emit that, and that is
    exactly why it is worth a guard: the cost of being wrong is not a bad tag.

    **The range, stated (TASKS row D7, 2026-09-27):** the fork fixed it, and our
    pin carries the fix (`cyanrip@221a1df:src/cyanrip_main.c:2353-2358` logs
    `Missing "=" in track metadata`). The guard stays, because refusing a
    malformed argument before spawning is the argv-chokepoint rule whatever the
    build does with it, and its message now says which builds overread.
    """
    from platterpus.adapters.cyanrip_backend import assert_meta_args_are_parseable

    for bad in ("12", "title=Roxanne", ""):
        with pytest.raises(RipError, match="track number"):
            assert_meta_args_are_parseable(["cyanrip", "-N", "-t", bad])
    # The shape we do emit is accepted.
    assert_meta_args_are_parseable(["cyanrip", "-N", "-t", "12=title=Roxanne"])


def test_the_blob_guard_runs_from_the_chokepoint_not_just_directly() -> None:
    """Reachability, not presence.

    CLAUDE.md's own history has a fully-implemented guard called from nowhere
    (`RipHandle.cancel`). This asserts the new check is wired into
    `assert_metadata_lookup_disabled`, which is the one function every route to
    the ripper passes through — including the scripted verb, which delegates here
    rather than restating the rule.
    """
    from platterpus.adapters.cyanrip_backend import assert_metadata_lookup_disabled

    with pytest.raises(RipError, match="truncates"):
        assert_metadata_lookup_disabled(
            ["cyanrip", "-N", "-a", "album=A: B:album_artist=C"]
        )


def test_split_on_unescaped_matches_how_cyanrips_parser_walks_the_blob() -> None:
    """The splitter is the thing the guard's correctness rests on, so pin it.

    Cases 1 and 5 of the measured harness, plus the degenerate ones. Note the
    escaping backslash is RETAINED: this function answers "where are the
    structural separators", not "what is the final text" — conflating those is
    how a validator ends up rejecting a legitimate value.
    """
    from platterpus.adapters.cyanrip_backend import split_on_unescaped

    assert split_on_unescaped("a:b", ":") == ["a", "b"]
    assert split_on_unescaped("a\\:b", ":") == ["a\\:b"]
    assert split_on_unescaped("a\\\\:b", ":") == ["a\\\\", "b"]
    assert split_on_unescaped("", ":") == [""]
    assert split_on_unescaped("album=A\\:B\\:C:album_artist=X", ":") == [
        "album=A\\:B\\:C",
        "album_artist=X",
    ]


def test_the_committed_probe_section_is_what_the_probe_generates() -> None:
    """`docs/seam-commands.md` §1a is generated; regeneration is what enforces it.

    **It was stale when this test was written**, and that is why it exists. The
    block carries `<!-- GENERATED by scripts/probe_argv_surface.py — do not
    hand-edit. -->` and nothing checked it, so when the probe grew the
    malformed-shape axis the committed table still said `26 probes` while the
    probe emitted 38. A "do not hand-edit" marker is a request; a regeneration
    diff is a check.

    Same mechanism `test_doc_version_stamps.py` requires of every generated doc it
    exempts from the version stamp — and this file is *shared with the cyanrip
    fork*, so a stale generated section here is a stale claim in their tree too.
    Their lap 32 §I found the identical shape in their own tree the same day: a
    version string that existed with no changelog entry to resolve it.
    """
    import importlib.util

    script = _REPO_ROOT / "scripts" / "probe_argv_surface.py"
    spec = importlib.util.spec_from_file_location("probe_fresh", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)

    shared = _REPO_ROOT / "docs" / "seam-commands.md"
    text = shared.read_text(encoding="utf-8")
    start_marker = "<!-- GENERATED by scripts/probe_argv_surface.py"
    assert start_marker in text, (
        "the generated marker is gone from docs/seam-commands.md — either the "
        "section was hand-edited away or the file moved"
    )
    start = text.index(start_marker)
    end = text.index("\n## 2a.", start)
    committed = text[start:end].strip()
    fresh = module.render(module.probe_all()).strip()
    assert committed == fresh, (
        "docs/seam-commands.md §1a is stale — regenerate with "
        "`python3 scripts/probe_argv_surface.py` and paste the block. "
        f"committed {len(committed)} chars, generated {len(fresh)}"
    )


def test_every_rip_asks_for_the_diagnostics_record() -> None:
    """**`-j` is the ONLY artifact for one whole failure class, and we shipped
    without it for the entire cyanrip era.**

    The fork's `PROVIDER-CONTRACT.md` P4 states that a run refused during argument
    validation *"opens no logfile at all"* — so for that class the `-j` record is
    the sole evidence cyanrip produces. Without it the only trace is our own
    capture of its stdout, which is our transcription of their words rather than
    their record, and the two are not the same artifact when the question is
    *"what did the ripper actually receive?"*.

    That class is not hypothetical: on 2026-08-02 a `-t 17=` for a 16-track disc
    made cyanrip refuse an entire rip in two seconds.
    """
    argv = _rip_argv()
    flag = "--diagnostics"
    assert flag in argv, "no diagnostics record requested — see PROVIDER-CONTRACT P4"
    assert argv.count(flag) == 1, (
        f"the rip argv carries {argv.count(flag)} {flag} flags. genopt makes a "
        f"repeated single-value option replace the previous one (genopt.h:582), "
        f"so a second one silently redirects the record — which is exactly what "
        f"broke the rig-check probe on 2026-09-07"
    )
    assert argv[argv.index(flag) + 1].startswith(DIAGNOSTICS_RECORD_PREFIX)


def test_the_rip_argv_carries_no_retired_short_option() -> None:
    """The fork retired `-j`, `-k`, `-u` and `-x` for its next build, `.23`: each
    exits 1 with `Unable to parse command line argument` (their round 32 lap 5,
    S10). A rip argv carrying one would be refused whole on `.23`, so the long
    forms are sent, which every build that takes the letters takes too (`.22`'s
    PROVIDER-CONTRACT lists both forms)."""
    argv = _rip_argv()
    retired = {"-j", "-k", "-u", "-x"} & set(argv)
    assert not retired, f"the rip argv sends retired short option(s) {retired}"


def test_the_diagnostics_path_is_relative_and_UNIQUE_per_rip() -> None:
    """**This test used to assert the wrong thing, confidently, and that is why
    the defect shipped green.**

    Its old name was `..._so_it_lands_with_the_rip`, and its docstring said a
    relative name *"puts the record beside the other artifacts and the evidence
    bundle picks it up"*. Both halves are false, and the rig run of 2026-09-07
    measured it: the child runs with `cwd=output_dir`, which is the rips ROOT —
    its own app log says `cwd=/home/rmccann/Music/rips` for all eight rips —
    while cyanrip creates the album folder itself from `-D` one or two levels
    below. So the record landed *above* every album folder; `cyanrip-diagnostics`
    appears **0 times** in that run's bundle MANIFEST, neither collected nor
    refused, because it was never in a directory the bundler reads.

    RELATIVE IS STILL RIGHT, for the reason the old docstring gave and which
    still holds: an absolute path would have to name the album folder cyanrip
    derives from `-D`, and predicting that is what cost a finished 14-track rip
    over one character (`CLAUDE.md`, the `‹` substitution). What was wrong was
    the FIXED name — chosen for predictability, it produced one mutable slot that
    eight rips overwrote in turn, and a race the same run made real when an
    abandoned reader kept writing for 15 minutes alongside later rips.

    So: relative, and unique. It is NOT put with the album's artifacts: a rip
    leaves only its .log, .cue and .platterpus.json there (the maintainer,
    2026-09-27). Each rip's report bundle collects it from the rips root by
    name (`diagnostics_record`, tested in `tests/test_diagnostics_record.py`).
    """
    argv = _rip_argv()
    path = argv[argv.index("--diagnostics") + 1]
    assert not path.startswith("/"), f"{path!r} is absolute"
    assert "/" not in path, f"{path!r} should be a bare filename in the rip's cwd"
    assert path.endswith(".json")
    # UNIQUENESS is the property this test exists for now. A fixed name passes
    # every assertion above, which is how the old version stayed green.
    assert path != f"{DIAGNOSTICS_RECORD_PREFIX}.json", (
        f"{path!r} is the fixed name again — every rip in an output root would "
        f"overwrite the previous one's record, and two concurrent rips would "
        f"race for it"
    )
    from platterpus.adapters.cyanrip_backend import diagnostics_record_name

    a = diagnostics_record_name(datetime(2026, 9, 7, 3, 7, 12, tzinfo=UTC))
    b = diagnostics_record_name(datetime(2026, 9, 7, 3, 7, 13, tzinfo=UTC))
    assert a != b, "two rips a second apart would still collide"
    assert a == "cyanrip-diagnostics-20260907T030712Z.json", a


def _rip_argv() -> list[str]:
    """A representative rip argv, built through the real builder.

    `_impl()` is this file's existing helper — the same construction every other
    argv test uses, so these two cannot pass against a differently-built subject
    than the rest of the suite.
    """
    return _impl()._build_rip_argv(
        "/dev/sr0",
        unknown=False,
        cover_art="embed",
        max_retries=3,
        read_offset_override=6,
    )


# --------------------------------------------------------------------------
# WHERE THE OUTPUT LANDS — the argv chokepoint's third guard.
#
# Prepared 2026-09-06 for round 16, against the cyanrip fork's lap 14 §5 item 4:
# an empty path component makes their `-D` absolute and a rip landed in
# `/Some Album`, exit 0. Their change makes the consequence concrete; the argv has
# always been ours to police, and `CLAUDE.md` requires the output half of the
# validation rule to be enforced AT THE CHOKEPOINT, not merely stated.
#
# Nothing invalid can reach it today — Settings refuses such a template, a
# hand-edited config is reset on load, and the script runner validates its
# candidate — so these tests are about the fourth route that forgets.
# --------------------------------------------------------------------------


def test_an_absolute_naming_scheme_is_refused_at_the_chokepoint() -> None:
    """A leading `/` writes the rip at the filesystem root, and exits 0 doing it."""
    from platterpus.adapters.cyanrip_backend import assert_metadata_lookup_disabled
    from platterpus.adapters.rip_backend import RipError

    with pytest.raises(RipError, match="absolute path"):
        assert_metadata_lookup_disabled(
            ["cyanrip", "-N", "-D", "/{album_artist}/{album}"]
        )
    with pytest.raises(RipError, match="absolute path"):
        assert_metadata_lookup_disabled(["cyanrip", "-N", "-F", "/{track}"])


def test_a_traversing_naming_scheme_is_refused_at_the_chokepoint() -> None:
    """`..` climbs above the folder the user chose. Both positions, because a
    check that only looks at the first segment misses `{a}/../../{b}`."""
    from platterpus.adapters.cyanrip_backend import assert_metadata_lookup_disabled
    from platterpus.adapters.rip_backend import RipError

    for scheme in ("../{album}", "{album_artist}/../../{album}", ".."):
        with pytest.raises(RipError, match=r"'\.\.' segment"):
            assert_metadata_lookup_disabled(["cyanrip", "-N", "-D", scheme])


def test_the_ordinary_scheme_and_lookalikes_are_left_alone() -> None:
    """The other side of the line, or the tests above would hold for a guard that
    refused everything.

    `a..b` is not a traversal — the segment is `a..b`, not `..` — and refusing it
    would break a legitimate album title. That is the case a naive substring check
    gets wrong.
    """
    from platterpus.adapters.cyanrip_backend import assert_metadata_lookup_disabled

    for scheme in (
        "{album_artist}/{album}",
        "{album_artist}/{album}/{track}",
        "a..b/{album}",
        "{album} (1..2)/{track}",
    ):
        assert_metadata_lookup_disabled(["cyanrip", "-N", "-D", scheme])


def test_EVERY_ROUTE_to_the_ripper_inherits_the_path_guard() -> None:
    """The property, which is not "the function works" but "nobody can miss it".

    The guard lives inside `assert_metadata_lookup_disabled` rather than beside it,
    for the reason that function's own comment already gives about the numeric and
    metadata checks: *called from HERE so every existing route picks it up without
    a second thing for a caller to remember.* Asserted by driving the **scripted**
    route — a different entry point that delegates to the chokepoint — rather than
    by grepping for a call.
    """
    from platterpus.uiscript.script import sanitise_cyanrip_args

    # That route reports rather than raises — it returns the reason as a string —
    # which is itself worth pinning: a caller that expected an exception would read
    # a refusal as a pass.
    refusal = sanitise_cyanrip_args(["-N", "-D", "/{album_artist}"])
    assert refusal is not None and "absolute path" in refusal, (
        f"the scripted route did not inherit the path guard: {refusal!r}"
    )

    # ...and the same route still accepts a legitimate scheme, so the assertion
    # above is not passing because the route refuses everything.
    assert sanitise_cyanrip_args(["-N", "-D", "{album_artist}/{album}"]) is None


def test_the_settings_validator_and_the_chokepoint_CANNOT_DISAGREE() -> None:
    """One decision, two callers — the relation neither side can state alone.

    The Settings message and the argv refusal are worded differently on purpose
    (one is for a person editing a field, the other for a developer who just added
    a route). What must never differ is *which* schemes they consider safe, so the
    two are compared over the same inputs rather than each checked against a list.
    """
    from platterpus.adapters.cyanrip_backend import assert_metadata_lookup_disabled
    from platterpus.adapters.rip_backend import RipError
    from platterpus.settings_validation import _validate_template

    schemes = [
        "%A/%d/%t",
        "/%A/%d",
        "../%A",
        "%A/../%d",
        "a..b/%A",
        "%A/%d",
        "..",
    ]
    compared = 0
    for scheme in schemes:
        issues = _validate_template("track_template", scheme, "Track template")
        settings_refuses = any(
            "relative path" in i.message or "can’t contain" in i.message for i in issues
        )
        try:
            assert_metadata_lookup_disabled(["cyanrip", "-N", "-D", scheme])
            argv_refuses = False
        except RipError:
            argv_refuses = True
        assert settings_refuses == argv_refuses, (
            f"{scheme!r}: Settings {'refuses' if settings_refuses else 'accepts'} "
            f"it but the argv chokepoint "
            f"{'refuses' if argv_refuses else 'accepts'} it"
        )
        compared += 1
    # FLOOR, and a non-triviality one: the loop must have seen both answers, or a
    # guard that refused everything (or nothing) would satisfy it.
    assert compared == len(schemes)


# --- the fork's new bare-apostrophe escape, and our output as its FIXED POINT ---
#
# Their change landed on `platterpus-fork` as c59dea3 (2026-09-06) and is
# ANNOUNCED-BUT-NOT-YET-IN-A-LAP at the time of writing: `crip_escape_bare_quotes`
# in `src/naming.c:49` now escapes an apostrophe the caller left bare, because
# `av_dict_parse_string`'s tokeniser treats `'` as a quote character and a bare one
# opened a run that swallowed every following field.
#
# The reason this is OUR test and not merely theirs: their fix is deliberately
# ASYMMETRIC, and the asymmetry is keyed on *us*. They escape a bare `'` and leave
# an already-escaped `\'` alone, specifically so our eleven `-a`/`-t` sites — all
# of which route through `_escape_meta_value` — do not get double-escaped into a
# literal backslash in the archival record. That makes "our escaper's output is a
# fixed point of their scanner" a property of the SEAM, which neither side's tests
# can assert alone: theirs pins their function against a fixture of our shapes,
# ours pins every shape we can actually emit against a transcription of their code.
#
# Transcribed from their source rather than from their description of it
# (CLAUDE.md: never state a mechanism in the other side's code without citing where
# you read it) — cyanrip `src/naming.c:49-67` at `origin/platterpus-fork` c59dea3.


def _crip_escape_bare_quotes(src: str) -> str:
    """A faithful transcription of cyanrip's ``crip_escape_bare_quotes``.

    ``src/naming.c:49`` on the fork. Byte-for-byte the same control flow: a
    backslash consumes the character after it (so an already-escaped apostrophe is
    passed through untouched), and any other apostrophe gains one.

    The trailing-backslash case matters and is preserved: ``(i + 1) < n`` means a
    lone ``\\`` at the very end does NOT consume anything and is copied as-is.
    """
    out: list[str] = []
    n = len(src)
    i = 0
    while i < n:
        if src[i] == "\\" and (i + 1) < n:
            out.append(src[i])
            i += 1
            out.append(src[i])
            i += 1
            continue
        if src[i] == "'":
            out.append("\\")
        out.append(src[i])
        i += 1
    return "".join(out)


def test_the_transcription_of_their_scanner_reproduces_their_own_measurements() -> None:
    r"""Pin the transcription against the three cases their commit message measured.

    Without this the fixed-point test below is a check against *my reading* of
    their C, and a wrong transcription would make our output look safe against a
    scanner that does not exist. Their commit c59dea3 states it measured all three
    ways through the real binary; these are those three.
    """
    # 1. A bare apostrophe is escaped, so the fields after it survive.
    assert (
        _crip_escape_bare_quotes("title=Don't Stop:artist=AA:isrc=II")
        == "title=Don\\'t Stop:artist=AA:isrc=II"
    )
    # 2. An already-escaped one is left exactly alone — the case that is ours.
    assert (
        _crip_escape_bare_quotes("title=Don\\'t Stop:artist=AA")
        == "title=Don\\'t Stop:artist=AA"
    )
    # 3. No apostrophe at all: untouched.
    assert _crip_escape_bare_quotes("title=Roxanne:artist=The Police") == (
        "title=Roxanne:artist=The Police"
    )


@settings(max_examples=400, suppress_health_check=[HealthCheck.too_slow])
@given(st.text(max_size=40))
def test_our_escaped_value_is_a_FIXED_POINT_of_their_scanner(value: str) -> None:
    r"""Their scanner must not change one byte of anything we send.

    This is the property their asymmetry exists to preserve, stated over every
    value we can emit rather than over a handful of examples. It holds because
    ``_escape_meta_value`` never emits a bare backslash: every ``\`` it writes is
    immediately followed by the character it escapes, so their left-to-right
    pairing reproduces our tokenisation exactly and every ``'`` is already inside a
    consumed pair.
    """
    ours = _escape_meta_value(value)
    assert _crip_escape_bare_quotes(ours) == ours, (
        f"cyanrip's crip_escape_bare_quotes would rewrite our escaped form of "
        f"{value!r}: we send {ours!r}, it would store "
        f"{_crip_escape_bare_quotes(ours)!r}"
    )


#: What a tag value can actually be by the time it reaches argv. Control
#: characters are excluded because the builder *refuses* them outright
#: (``settings_validation`` rejects any C0 char: a NUL truncates the argv string
#: and `subprocess` raises on it mid-rip), so feeding them here would test the
#: refusal, not the escaping. `test_the_blob_strategy_excludes_only_what_the_
#: builder_REFUSES` pins that this exclusion is the guard's and not the test's.
#:
#: **Excluded by the builder's own predicate, ``is_control_char``, not by Unicode
#: category.** The strategy excluded categories Cc and Cs, which is C0, DEL and C1;
#: but ``is_control_char`` was widened on 2026-09-25 to the line and paragraph
#: separators too (U+2028, U+2029: categories Zl and Zp, every viewer breaks a line
#: at them), and the builder refuses them as control characters. So hypothesis now
#: and then drew a title holding U+2028 and the property "failed" on a refusal it
#: was never meant to test (the pre-existing failure found on main, 2026-12-03).
#: The builder is right (decision of 2026-09-25); the strategy was narrower than
#: its own comment, so it now asks the one definition.
_TAG_TEXT = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",)).filter(
        lambda ch: not is_control_char(ch)
    ),
    max_size=24,
).filter(lambda v: v.strip() not in {".", ".."})


@settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
@given(album=_TAG_TEXT, artist=_TAG_TEXT, title=_TAG_TEXT)
# The example hypothesis found on 2026-12-03: a title holding U+2028. Kept as a
# regression: the property's refusal branch below says what the builder does with
# it, so the example runs against the real builder rather than being filtered out.
@example(album="A", artist="B", title="\u2028")
@example(album="x\u2029y", artist="B", title="T")
def test_the_whole_ASSEMBLED_blob_is_a_fixed_point_too(
    album: str, artist: str, title: str
) -> None:
    """Not just a value — the ``key=value:key=value`` blob as it reaches argv.

    A per-value property is not enough: their function runs over the *whole* ``-a``
    and ``-t`` string, separators included, so the interleaving is part of the
    subject. Driven through the real argv builder rather than a hand-assembled
    string, because the assembly is the part a test could get wrong in the same
    direction as the code.
    """
    meta = RipMetadata(
        album_artist=artist,
        album_title=album,
        year="",
        genre="",
        tracks=(TrackTag(1, title, artist),),
    )

    def _build() -> list[str]:
        return _impl()._build_rip_argv(
            "/dev/sr0",
            unknown=False,
            cover_art="",
            max_retries=5,
            read_offset_override=None,
            release_id="",
            track_template="",
            metadata=meta,
        )

    # Every value either reaches argv as a fixed point of their scanner, or is
    # refused, as a control character, exactly when the one definition names one.
    if any(is_control_char(ch) for ch in album + artist + title):
        with pytest.raises(RipError, match="control character"):
            _build()
        return
    argv = _build()
    blobs = [argv[i + 1] for i, token in enumerate(argv) if token in ("-a", "-t")]
    for blob in blobs:
        assert _crip_escape_bare_quotes(blob) == blob, (
            f"their scanner would rewrite the blob we send: {blob!r} -> "
            f"{_crip_escape_bare_quotes(blob)!r}"
        )


def test_the_fixed_point_property_is_NOT_VACUOUS() -> None:
    r"""It would fail if either side stopped holding up its half.

    A fixed-point assertion passes trivially against a scanner that does nothing,
    so this pins the two ways the pair can break:

    * **we stop escaping** — a bare ``'`` IS rewritten, which is the whole point of
      their change and proves the transcription is not a no-op;
    * **they escape unconditionally** — the variant their commit rejected turns our
      ``\'`` into ``\\'`` and puts a literal backslash in the archival record.
    """
    # (1) Their scanner is not a no-op: an unescaped apostrophe changes.
    assert _crip_escape_bare_quotes("Don't") != "Don't"

    # (2) The rejected variant — escape every apostrophe, escaped or not — would
    #     corrupt what we send, which is why the asymmetry is load-bearing.
    def _naive(src: str) -> str:
        return src.replace("'", "\\'")

    ours = _escape_meta_value("Don't")
    assert ours == "Don\\'t"
    assert _naive(ours) == "Don\\\\'t", "the double-escape their fix avoids"
    assert _naive(ours) != ours


_NUMBER_WORDS: dict[str, int] = {
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
}


def test_the_docstrings_COUNT_of_escaping_call_sites_is_the_measured_one() -> None:
    r"""``assert_meta_args_are_parseable`` names how many places build a tag pair.

    It said **twelve** while the module had **eleven**, and the drift was found by
    the cyanrip fork counting our call sites from our own source for a change of
    theirs that depends on the number. A count written in prose decays the first
    time a field is added or removed, silently, in the exact document that argues
    the chokepoint exists *because* per-site discipline decays — so it is measured
    here rather than remembered.

    Deliberately not asserting a literal: the point is that the sentence and the
    code agree, so adding a twelfth tag and updating the word both pass, and doing
    only one of the two fails naming which.
    """
    import inspect

    from platterpus.adapters import cyanrip_backend

    source = inspect.getsource(cyanrip_backend)
    # Call sites, not the definition and not prose: `_escape_meta_value(` with an
    # argument, excluding the `def` line and backtick-quoted mentions in comments.
    sites = [
        line
        for line in source.splitlines()
        if "_escape_meta_value(" in line
        and not line.lstrip().startswith("def ")
        and "`_escape_meta_value`" not in line
        and "#" not in line.split("_escape_meta_value(")[0]
    ]
    measured = len(sites)
    assert measured >= 8, (
        f"only {measured} call sites found — the matcher has probably stopped "
        "matching rather than the code having shrunk"
    )

    doc = cyanrip_backend.assert_meta_args_are_parseable.__doc__ or ""
    match = re.search(
        r"every one of the (\w+) places that build a pair", doc, re.IGNORECASE
    )
    assert match is not None, (
        "the sentence this test pins has been reworded; update the pattern or "
        "drop the count from the docstring"
    )
    word = match.group(1).lower()
    assert word in _NUMBER_WORDS, f"unrecognised number word {word!r} in the docstring"
    assert _NUMBER_WORDS[word] == measured, (
        f"the docstring says {word} ({_NUMBER_WORDS[word]}) call sites build a tag "
        f"pair; {measured} do. Whichever is right, the other is now misleading a "
        "reader — and the fork reads this number out of our source."
    )


def test_the_blob_strategy_excludes_only_what_the_builder_REFUSES() -> None:
    """The narrowing above is the *builder's* rule, not a convenience of the test.

    A property test that quietly drops the inputs it finds inconvenient has
    narrowed its own population — CLAUDE.md's *"what does my stand-in do that the
    real thing does not?"*. So each exclusion is pinned to the refusal that makes
    it unreachable, and the day the builder stops refusing one of them this fails
    and the strategy has to widen.
    """

    def _build(album: str) -> None:
        _impl()._build_rip_argv(
            "/dev/sr0",
            unknown=False,
            cover_art="",
            max_retries=5,
            read_offset_override=None,
            release_id="",
            track_template="",
            metadata=RipMetadata(
                album_artist="A",
                album_title=album,
                year="",
                genre="",
                tracks=(TrackTag(1, "T"),),
            ),
        )

    with pytest.raises(RipError, match="control character"):
        _build("Green\x00Day")
    with pytest.raises(RipError, match="control character"):
        _build("Green\x1fDay")
    # The line and paragraph separators and NEL: Zl, Zp and C1, refused as control
    # characters since 2026-09-25, so the strategy excludes them too.
    for separator in ("\u2028", "\u2029", "\x85"):
        with pytest.raises(RipError, match="control character"):
            _build(f"Green{separator}Day")
    with pytest.raises(RipError):
        _build("..")

    # ...and an ordinary value with every character the strategy DOES emit is
    # accepted, so the filter is not silently excluding the interesting ones.
    _build("Don't: A\\B = C ∶ 日本語 — “quoted”")


def test_the_track_range_check_says_so_when_it_CANNOT_run(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A skipped guard and a passed guard must not look the same in the log.

    The `-t` range check is conditional on `disc_track_total`, and two UI callers
    pass ``getattr(self, "_current_num_tracks", 0) or None`` — so an unknown count
    makes it silently not happen, on the one path where an out-of-range ``-t``
    costs the whole rip in two seconds (docs/testing.md §5.m).

    *Can this check be satisfied by finding nothing?* applied to a guard rather
    than a test. It is a log line, not a refusal: failing a rip because we do not
    know the track count would trade a rare defect for a common one.
    """
    from platterpus.adapters import cyanrip_backend

    meta = RipMetadata(tracks=[TrackTag(number=1, title="one")])
    with caplog.at_level(logging.WARNING):
        args = cyanrip_backend._metadata_args(meta, None, None)
    assert any("range check did NOT run" in r.message for r in caplog.records), (
        f"an unknown track total skipped the guard silently: {caplog.text!r}"
    )
    assert "-t" in args, "the tags must still be sent — this is a log, not a refusal"

    caplog.clear()
    with caplog.at_level(logging.WARNING):
        cyanrip_backend._metadata_args(meta, None, 14)
    assert not any("range check did NOT run" in r.message for r in caplog.records), (
        "the warning fired when the total WAS known, so it says nothing"
    )


def test_a_rip_keeps_reading_past_a_byte_that_is_not_utf8(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real rip Popen, against a stand-in binary that prints Latin-1.

    Until 2026-09-25 the rip pipe was opened ``text=True`` with no ``errors``
    policy, so the first byte that was not UTF-8 raised ``UnicodeDecodeError``
    and the worker's read loop stopped reading the ripper, losing the line
    before it too. A disc's CD-TEXT is a realistic source: it is often Latin-1.
    """
    binary = tmp_path / "cyanrip"
    binary.write_text(
        "#!/bin/sh\nprintf 'before\\nCD-TEXT: caf\\351\\nafter\\n'\n", encoding="utf-8"
    )
    binary.chmod(0o755)
    impl = CyanripImpl(binary_path=str(binary))
    monkeypatch.setattr(impl, "version", lambda: "cyanrip 0.9.3")
    handle = impl.rip(
        drive="/dev/sr0",
        release_id="",
        output_dir=tmp_path / "out",
        track_template="%t - %n",
        disc_template="",
    )
    lines = list(handle.log_lines())
    handle.wait(timeout=10)
    assert lines == ["before", "CD-TEXT: caf\ufffd", "after"]


def test_the_handle_carries_the_build_tag_the_argv_was_built_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The banner read at spawn reaches the handle, so the exit is read by it.

    What an exit code means depends on the build (`ripper_exit_class`: from fork
    release 36 a 74 is the disc or drive, before it every failure is 1). The
    backend already read the banner to gate the argv's flags and then dropped it,
    so the worker could not tell which convention the code it reaped was in.
    """
    binary = tmp_path / "cyanrip"
    binary.write_text("#!/bin/sh\nexit 74\n", encoding="utf-8")
    binary.chmod(0o755)
    impl = CyanripImpl(binary_path=str(binary))
    monkeypatch.setattr(
        impl, "version", lambda: "cyanrip 0.9.4-rc3 (platterpus-fork-g5f1d036)"
    )
    handle = impl.rip(
        drive="/dev/sr0",
        release_id="",
        output_dir=tmp_path / "out",
        track_template="%t - %n",
        disc_template="",
    )
    list(handle.log_lines())
    assert handle.wait(timeout=10) == 74
    assert handle.build_tag == "platterpus-fork-g5f1d036"


# --- -l is range-checked against the disc (TASKS conv.argv-range, 2026-09-25) ---


def _l_argv(only_tracks: tuple[int, ...], total: int | None) -> list[str]:
    return _impl()._build_rip_argv(
        "/dev/sr0",
        unknown=False,
        cover_art="embed",
        max_retries=5,
        read_offset_override=6,
        only_tracks=only_tracks,
        disc_track_total=total,
    )


def test_a_track_the_disc_does_not_have_is_not_sent_in_dash_l(caplog) -> None:
    """cyanrip refuses the WHOLE rip on an out-of-range `-l N` (provider contract,
    round-26-lap-01-provider-contract-g37f946b.md:115), the `-t 17=` failure in a
    different flag. The track table's rows come from the MusicBrainz release, so
    a medium listing 18 tracks for a 16-track disc put `-l 17` one tick away."""
    with caplog.at_level(logging.WARNING):
        argv = _l_argv((3, 17, 0), 16)
    assert argv[argv.index("-l") + 1] == "3"
    assert any("[17, 0]" in r.getMessage() for r in caplog.records), (
        "the dropped tracks were not logged"
    )


def test_no_selected_track_on_the_disc_REFUSES_rather_than_ripping_everything() -> None:
    """Dropping every number would drop `-l` itself, which means "rip the whole
    disc". That is not what was asked, so the rip is refused with a message the
    user can act on."""
    with pytest.raises(RipError, match=r"has 16 track\(s\)"):
        _l_argv((17, 18), 16)


def test_an_in_range_track_list_is_sent_unchanged() -> None:
    argv = _l_argv((1, 16), 16)
    assert argv[argv.index("-l") + 1] == "1,16"


def test_an_UNKNOWN_track_total_sends_the_list_and_says_the_check_did_not_run(
    caplog,
) -> None:
    with caplog.at_level(logging.WARNING):
        argv = _l_argv((3, 17), None)
    assert argv[argv.index("-l") + 1] == "3,17"
    assert any("did NOT run" in r.getMessage() for r in caplog.records)


#: Numeric flags range-checked by the BUILDER, which knows the disc, rather than
#: by the chokepoint's `_load_arg_ranges`, which sees only the argv. Each names
#: the test that proves the check. **A new numeric flag must join one of the two.**
_RANGED_IN_BUILDER: dict[str, str] = {
    "-l": "test_a_track_the_disc_does_not_have_is_not_sent_in_dash_l",
    "-c": "the disc position check in `_disc_position` (number >= 1, <= total)",
    "-t": "the track-number drop in `_metadata_args` (2026-08-02, §5.m)",
}

#: A value that is a number, a number list, a position (`1/2`) or a
#: numbered tag (`3=title=…`): the shapes whose meaning is a range.
_NUMERIC_VALUE = re.compile(r"^(?:-?\d+(?:,\d+)*|\d+/\d+|\d+=.*)$")


def test_every_NUMERIC_flag_the_builder_sends_has_a_range_check() -> None:
    """The half of `conv.argv-range` nothing enforced: a sweep, not a list.

    The builder is driven with every option on, and every flag whose value is
    numeric must be range-checked either at the chokepoint or in the builder.
    A new numeric flag added with no range check fails here, before a hardware
    run finds out that cyanrip refuses it.
    """
    from platterpus.adapters.cyanrip_backend import _load_arg_ranges

    meta = RipMetadata(
        album_title="A",
        disc_number=1,
        total_discs=2,
        tracks=(TrackTag(1, "One", "X"), TrackTag(2, "Two", "X")),
    )
    argv = _impl()._build_rip_argv(
        "/dev/sr0",
        unknown=False,
        cover_art="embed",
        max_retries=5,
        read_offset_override=6,
        metadata=meta,
        secure_rerip_matches=3,
        read_speed=8,
        only_tracks=(1, 2),
        disc_track_total=2,
    )
    numeric = {
        flag
        for flag, value in zip(argv, argv[1:], strict=False)
        if flag.startswith("-") and _NUMERIC_VALUE.match(value)
    }
    # FLOOR: seven measured (-s -r -Z -S -l -c -t). A builder that stopped
    # emitting them, or a pattern that stopped matching, must not pass.
    assert len(numeric) >= 7, sorted(numeric)
    covered = set(_load_arg_ranges()) | set(_RANGED_IN_BUILDER)
    unchecked = sorted(numeric - covered)
    assert not unchecked, (
        f"numeric flag(s) {unchecked} reach cyanrip with no range check. Add the "
        "range to `_load_arg_ranges` (the chokepoint) or check it in the builder "
        "and list it in `_RANGED_IN_BUILDER` with the test that proves it."
    )
    stale = sorted(set(_RANGED_IN_BUILDER) - numeric)
    assert not stale, f"listed but no longer sent: {stale}"


# --- %N / %M: filled in by us, from the checked disc position (decision 3A) ---


def _scheme_argv(meta: RipMetadata, template: str) -> list[str]:
    return _impl()._build_rip_argv(
        "/dev/sr0",
        unknown=False,
        cover_art="embed",
        max_retries=5,
        read_offset_override=6,
        metadata=meta,
        track_template=template,
    )


def test_the_DISC_codes_become_the_position_sent_as_dash_c() -> None:
    """`%N`/`%M` are written from the same checked position as `-c`, so a folder
    name cannot disagree with the disc tags."""
    argv = _scheme_argv(
        RipMetadata(album_title="X", disc_number=2, total_discs=3),
        "%A/%d/CD %N of %M/%t - %n",
    )
    assert argv[argv.index("-c") + 1] == "2/3"
    assert argv[argv.index("-D") + 1] == "{album_artist}/{album}/CD 2 of 3"
    assert not any("{disc" in a or "{totaldiscs" in a for a in argv)


def test_an_UNUSABLE_disc_position_never_names_a_folder_disc() -> None:
    """At the pins we ship, cyanrip renders a key with no value as its own NAME
    (`cyanrip@221a1df:src/naming.c:253` and `:398`), so leaving `%N` to its
    `{disc}` on a disc whose `-c` was dropped wrote a folder called "disc". The
    code now drops out instead, as `%Y` does on a dateless disc."""
    argv = _scheme_argv(
        RipMetadata(album_title="X", disc_number=3, total_discs=2),
        "%A/%d/CD %N/%t - %n",
    )
    assert "-c" not in argv
    assert argv[argv.index("-D") + 1] == "{album_artist}/{album}/CD "


def test_an_ESCAPED_disc_code_stays_literal() -> None:
    assert scheme_from_template("%%N", disc="2", discs="3") == "%N"


# --- The overwrite guard's folder IS the argv's -D (one computation, two callers) ---
#
# The guard predicted the album folder from the DISC template as disc 1 of 1 while
# the argv built `-D` from the TRACK template with the real disc position, and a
# re-rip wrote over a finished rip without a prompt (review R4, R5, 2026-09-28).
# The property below is the relation between the two callers, which no test of
# either one alone can state.

_ALBUM: Final[RipMetadata] = RipMetadata(album_artist="Art", album_title="Alb")

#: Each drifted once or is a boundary of the split: the disc template's shape, a
#: year folder, a `%N`/`%M` folder on a later disc, an UNUSABLE position (the code
#: drops out), an escaped `%%`, a typed brace, and a template with no folder part.
_FOLDER_CASES: Final[tuple[tuple[str, RipMetadata], ...]] = (
    ("%A/%d/%t - %n", _ALBUM),
    ("%A/%d (%Y)/%t - %n", replace(_ALBUM, year="2000-05-01")),
    ("%A/%Y - %d/%t - %n", _ALBUM),
    ("%A/%d (Disc %N of %M)/%t - %n", replace(_ALBUM, disc_number=2, total_discs=3)),
    ("%A/%d (Disc %N)/%t - %n", replace(_ALBUM, disc_number=3, total_discs=2)),
    ("%A/%%Y {x}/%d/%t - %n", _ALBUM),
    ("%t - %n", _ALBUM),
)


def test_the_overwrite_guards_folder_scheme_IS_the_argvs_dash_D() -> None:
    from platterpus.adapters.cyanrip_backend import album_folder_scheme

    compared: list[str | None] = []
    for template, meta in _FOLDER_CASES:
        argv = _scheme_argv(meta, template)
        sent = argv[argv.index("-D") + 1] if "-D" in argv else None
        assert album_folder_scheme(template, meta) == sent, (template, meta, sent)
        compared.append(sent)
    # Non-trivial: the cases include a later disc, a folder-less template, and a
    # position the chokepoint drops, so agreement is not silence equal to silence.
    assert len(compared) == len(_FOLDER_CASES) >= 7
    assert "{album_artist}/{album} (Disc 2 of 3)" in compared, compared
    assert "{album_artist}/{album} (Disc )" in compared, compared
    assert None in compared, compared


@pytest.mark.parametrize(
    ("template", "changes", "folder"),
    [
        # The track template's folder, not a disc template's.
        ("%A/%d (%Y)/%t - %n", {"year": "2000-05-01"}, "Art/Alb (2000)"),
        # The disc of the set, from the position sent as `-c`.
        (
            "%A/%d (Disc %N)/%t - %n",
            {"disc_number": 2, "total_discs": 2},
            "Art/Alb (Disc 2)",
        ),
        # A tag value's `:` is cyanrip's look-alike on disk.
        ("%A/%d/%t - %n", {"album_title": "Best: Hits"}, "Art/Best∶ Hits"),
        # The folder is rendered from the ALBUM's tags: cyanrip fills `artist`
        # from `album_artist` (`cyanrip@f8ebf48:src/cyanrip_main.c:1724`), and a
        # track's own `title` has no value there, so it renders as its name
        # (`cyanrip@f8ebf48:src/naming.c:331`, the same fallback
        # `_path_schemes` cites at the pins).
        ("%a/%d/%t - %n", {}, "Art/Alb"),
        ("%A/%d - %n/%t", {}, "Art/Alb - title"),
        # No folder part: no `-D` is sent, and cyanrip writes its own default,
        # which for our rip is `<album> [FLAC]`.
        ("%t - %n", {}, "Alb [FLAC]"),
        # cyanrip trims spaces and tabs at the edges of every path component
        # (`cyanrip@e0471f4:src/naming.c:416-450`, called at :497), so the folder
        # it writes has none; a prediction that kept them names another folder.
        ("%A / %d \t/%t - %n", {}, "Art/Alb"),
    ],
)
def test_predicted_album_folder_renders_the_dash_D_the_rip_sends(
    template: str, changes: dict[str, object], folder: str
) -> None:
    from platterpus.adapters.cyanrip_backend import predicted_album_folder

    meta = replace(_ALBUM, **changes)  # type: ignore[arg-type]  # test table
    assert predicted_album_folder(template, meta) == folder


def test_the_default_folder_we_predict_is_the_one_the_fork_documents() -> None:
    """A folder-less template leaves cyanrip its default `-D`. We predict it, so it
    is held to the fork's own words, not to our memory of them: the `-D` row of
    the newest provider contract filed in our tree. And its reduction for our rip
    rests on two facts about our argv, each checked here."""
    import re

    from test_argv_surface_agreement import newest_provider_contract

    from platterpus.adapters import cyanrip_backend

    contract = newest_provider_contract().read_text(encoding="utf-8")
    row = re.search(
        r"^\| `-D` \| `--folder-scheme` \| Directory naming scheme "
        r"\(default: (?P<default>.+)\) \|$",
        contract,
        re.MULTILINE,
    )
    assert row is not None, "the contract has no `-D` row to read the default from"
    assert row.group("default") == cyanrip_backend.CYANRIP_DEFAULT_FOLDER_SCHEME
    # The reduction to `{album} [FLAC]`: the conditional is on a tag we never send,
    # and the format is FLAC on every rip. Read off a real argv with every album
    # field filled, not off our source (whose comments name the tag).
    full = replace(_ALBUM, year="2000-05-01", disc_number=1, total_discs=1)
    assert not any("releasecomment" in arg for arg in _scheme_argv(full, "%A/%d/%t")), (
        "a releasecomment tag is sent now, so the default's conditional can be true"
    )
    argv = _scheme_argv(_ALBUM, "%t - %n")
    assert argv[argv.index("-o") + 1] == "flac", argv
    assert "-D" not in argv, argv


def test_the_rip_argv_chokepoint_refuses_measure_accurate_stream(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`.38`'s `--measure-accurate-stream` never leaves the rip argv builder (the
    fork's round 45 lap 9 S10): asserted at the builder, not only at the helper,
    by making one of its own gated sends hand it the flag."""
    from platterpus.adapters import cyanrip_backend

    plain = _impl()._build_rip_argv(
        "/dev/sr0", unknown=False, cover_art="", max_retries=5, read_offset_override=6
    )
    assert "--measure-accurate-stream" not in plain  # floor: the builder ran
    monkeypatch.setattr(
        cyanrip_backend,
        "lock_tray_args",
        lambda _tag, _wanted: ["--measure-accurate-stream"],
    )
    with pytest.raises(RipError, match="do not measure accurate stream"):
        _impl()._build_rip_argv(
            "/dev/sr0",
            unknown=False,
            cover_art="",
            max_retries=5,
            read_offset_override=6,
        )


def test_the_classical_tags_reach_the_t_blob_escaped_and_parse_back() -> None:
    """TASKS R213: each track's work and movement tags go to cyanrip in its `-t`
    blob, a colon in a work title escaped, and the blob parses back whole."""
    from platterpus.classical_tags import ClassicalTags
    from platterpus.cyanrip_cli import split_on_unescaped, unescape_meta_value

    tags = ClassicalTags(
        work="Five Flower Songs, op. 47",
        movement_name="No. 1. To Daffodils: a = b",
        movement_number=1,
        movement_total=5,
        composer="Benjamin Britten",
    )
    meta = RipMetadata(tracks=(TrackTag(1, title="T", classical=tags),))
    args = _metadata_args(meta, release_id="", disc_track_total=1)
    blob = args[args.index("-t") + 1].partition("=")[2]
    pairs = {}
    for chunk in split_on_unescaped(blob, ":"):
        key, value = split_on_unescaped(chunk, "=")
        pairs[key] = unescape_meta_value(value)
    assert pairs == {
        "title": "T",
        "work": "Five Flower Songs, op. 47",
        "movementname": "No. 1. To Daffodils: a = b",
        "movement": "1",
        "movementtotal": "5",
        "composer": "Benjamin Britten",
    }
    # A track MusicBrainz states nothing for carries none of the keys.
    plain = _metadata_args(RipMetadata(tracks=(TrackTag(1, title="T"),)), "", 1)
    assert plain == ["-t", "1=title=T"]
