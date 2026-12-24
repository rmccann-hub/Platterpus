"""What this rip is *about to* do, in plain words, before anything spawns.

**Why this module exists.** The app builds the ripper's argv, so which flags a
rip carries is Platterpus's decision — not the user's, and not cyanrip's. Up to
now the only way to learn what a rip actually ran was to read the finished
artifact: the `Invoked as:` line in cyanrip's log, or the `ripper_argv` field in
our JSON report. Both are *post-mortem*. On a 50–70 minute rip of a pressed disc
that is the wrong end of the process to find out that a flag you assumed was on
was off — the maintainer's words, 2026-08-06: *"worth checking they're on before
you start rather than discovering afterwards."*

The case that prompted it is real and is not a bug: `-Z` (cyanrip's secure
re-read) is **on by default at 2**, but the default mode is **dynamic** — pass 1
runs *without* `-Z` at full speed and only the tracks that miss AccurateRip are
re-read with it. That is the right default for a healthy disc and the wrong one
for a session whose purpose is to exercise the secure-re-read path. Nothing in
the app said so before the rip; both facts were only visible afterwards, in two
different files.

**What this is, precisely.** A pure function that turns the rip parameters into
lines of text. It spawns nothing, touches no Qt, and reads no disc — so it is
unit-testable, and the worker can emit it on its very first line before the
backend is even constructed.

**What this is NOT: a second copy of the argv builder.** It deliberately does not
*construct* an argv. There is exactly one argv builder
(:meth:`platterpus.adapters.cyanrip_backend.CyanripBackend._build_rip_argv`) and
a second implementation of the same decisions would drift the first time one of
them changed — the failure mode this project's Critical rule #12 keeps naming.
What it does instead is describe the *inputs* to that builder and the one
decision the worker makes above it (dynamic vs uniform secure re-read), naming
the flag each input becomes so a reader can line the plan up against the
`Invoked as:` line afterwards. If the two ever disagree, that is a finding — and
you can only notice it because both exist.
"""

from __future__ import annotations

from platterpus.adapters import cyanrip_backend as backend
from platterpus.adapters import reread_until_accuraterip_args as _until
from platterpus.adapters.reread_time_limit_args import REREAD_TIME_LIMIT_FLAG
from platterpus.config import DEFAULT_RERIP_OFFSET_VARIANT
from platterpus.cyanrip_cli import (
    DEFAULT_MAX_RETRIES,
    retries_flag_value,
    whole_track_reads_allowed,
)
from platterpus.diagnostics_record import DIAGNOSTICS_FLAG

# The prefix every plan line carries: grep-able in the app log, distinct in the
# live log above the ripper's output; a constant so tests match what ships.
PLAN_PREFIX: str = "[plan]"

# The two secure-re-read modes, named as the report's `secure_rerip_mode` names
# them, so the pre-rip plan and the post-rip JSON use one word for one thing.
MODE_OFF: str = "off"
MODE_DYNAMIC: str = "dynamic"
MODE_UNIFORM: str = "uniform"


def secure_rerip_mode(matches: int, dynamic: bool) -> str:
    """Which secure-re-read mode a given pair of settings produces.

    Mirrors the worker's own decision (``rip_worker`` computes
    ``dynamic_secure`` exactly this way). It lives here as a named function so
    the plan, the report and the tests all ask one question of one place rather
    than three copies of an ``and``.
    """
    if matches <= 0:
        return MODE_OFF
    return MODE_DYNAMIC if dynamic else MODE_UNIFORM


def describe_rip_plan(
    *,
    secure_rerip_matches: int,
    secure_rerip_dynamic: bool,
    rerip_offset_variant: bool = DEFAULT_RERIP_OFFSET_VARIANT,
    second_read_without_accuraterip: bool = False,
    max_retries: int = 5,
    read_speed_mode: str = "fixed",
    read_speed: int = 0,
    force_overread: bool = False,
    prefer_disc_isrc: bool = False,
    read_offset_override: int | None = None,
    only_tracks: tuple[int, ...] = (),
    disc_track_total: int | None = None,
    cover_art: str = "",
    output_format: str = "flac",
) -> list[str]:
    """Render the plan for a rip about to start, one line per decision.

    Every line names the cyanrip flag the setting becomes (or says plainly that
    it becomes no flag), so the plan can be checked against the artifact's
    ``Invoked as:`` line without knowing the codebase. Keyword-only on purpose:
    ten same-typed parameters positionally is how a `-Z` value ends up in the
    `-r` slot.

    Returns the lines **without** the prefix already attached? No — with it. The
    caller emits them verbatim; a caller that had to remember to add a prefix is
    a caller that will one day forget.
    """
    mode = secure_rerip_mode(secure_rerip_matches, secure_rerip_dynamic)
    lines: list[str] = [
        f"{PLAN_PREFIX} This rip's settings, before anything runs "
        "(compare against the ripper's own 'Invoked as:' line afterwards):"
    ]

    # --- Secure re-read (-Z). The one that prompted this module, so it goes
    # first and gets the most words: its ON/OFF state is not the whole answer,
    # because "on" splits into two modes that read the disc very differently.
    if mode == MODE_OFF:
        lines.append(
            f"{PLAN_PREFIX}   Secure re-read (-Z): OFF. Every track is read ONCE. "
            "A read error is still retried (-r), but a track that reads "
            "'successfully' the first time is never re-read to check it agrees "
            "with itself."
        )
    elif mode == MODE_DYNAMIC:
        # "-Z N" is N reads matching one more, so N+1 identical in all
        # (`cyanrip@faec4a8:src/cyanrip_main.c:997-1012`). This said "ON at 2
        # matching reads" until 2026-09-28, the same one-short count the Settings
        # label had.
        lines.append(
            f"{PLAN_PREFIX}   Secure re-read (-Z): ON at -Z {secure_rerip_matches} "
            f"({secure_rerip_matches + 1} identical reads to trust a track), in "
            "DYNAMIC mode — so the FIRST pass carries NO -Z "
            "and reads the whole disc once at speed. Only tracks that then miss "
            f"AccurateRip are re-read with -Z {secure_rerip_matches}."
        )
        lines.append(
            f"{PLAN_PREFIX}   → If you wanted -Z on EVERY track from the first "
            "read, turn ON 'Verify every track with a second read (EAC-style "
            "Test & Copy)' on Configure Platterpus…'s Accuracy tab. On a disc that "
            "fully matches AccurateRip, dynamic mode means -Z is never applied at "
            "all and the rip's secure-re-read counters stay at single-pass values."
        )
    else:
        lines.append(
            f"{PLAN_PREFIX}   Secure re-read (-Z): ON at -Z {secure_rerip_matches}, "
            "in UNIFORM mode — every track on every pass is read until it has "
            f"{secure_rerip_matches + 1} identical reads (EAC-style Test & Copy)."
        )
    if mode == MODE_DYNAMIC:
        # The owner's word of 2026-10-20: read twice by default.
        lines.append(
            f"{PLAN_PREFIX}   Disc AccurateRip can't vouch for (not in its "
            "database, or the lookup failed): "
            + (
                f"EVERY track is read again with -Z {secure_rerip_matches} and the "
                "reads compared ('reads agree' is not an AccurateRip verification)."
                if second_read_without_accuraterip
                else "kept on the one fast read (the second read is off in Settings)."
            )
        )
        lines.append(
            f"{PLAN_PREFIX}   'Partially accurate' tracks re-read: "
            + ("YES" if rerip_offset_variant else "no")
            + " (dynamic mode only; a track where only one frame matched "
            + (
                "AccurateRip is re-read until reads agree)"
                if rerip_offset_variant
                else "AccurateRip is accepted as-is)"
            )
        )

    # --- Read speed (-S). The ladder's first pass deliberately sends no -S at
    # all, which is the part people misread as "no speed control".
    if read_speed_mode == "auto_ladder":
        lines.append(
            f"{PLAN_PREFIX}   Read speed (-S): adaptive ladder. Pass 1 sends NO "
            "-S (the drive's own maximum); slower rungs are only used if a pass "
            "finishes with unrecoverable read errors."
        )
    elif read_speed > 0:
        lines.append(
            f"{PLAN_PREFIX}   Read speed (-S): fixed at {read_speed}x for every pass."
        )
    else:
        lines.append(
            f"{PLAN_PREFIX}   Read speed (-S): not sent — fixed mode at 0 means "
            "the drive's own maximum."
        )

    # --- Everything else, one line each. Short by design: these are the flags
    # that are simply on or off, with no second mode hiding inside them.
    lines.append(
        f"{PLAN_PREFIX}   Read offset (-s): "
        + (
            f"{read_offset_override:+d} samples"
            if read_offset_override is not None
            else "not overridden — the drive's stored offset is used"
        )
    )
    lines.append(
        f"{PLAN_PREFIX}   Overread into lead-in/lead-out (-O): "
        + ("ON" if force_overread else "off")
    )
    lines.append(  # asked for, not promised: only a build that lists it gets it
        f"{PLAN_PREFIX}   Prefer the disc's own ISRC ({backend.PREFER_DISC_ISRC_FLAG}): "
        + (
            "ON, where the ripper build supports it"
            if prefer_disc_isrc
            else "off — tracks carry MusicBrainz's ISRC"
        )
    )
    lines.append(  # sent to every build that lists them, no setting (TASKS R117)
        f"{PLAN_PREFIX}   Keep the read AccurateRip matches at the re-read limit "
        f"({backend.PREFER_ACCURATERIP_MATCH_FLAG}): ON, where the build supports "
        "it. The securing pass stops a track's re-reads after the larger of 5x "
        f"its length and 2x its first read ({REREAD_TIME_LIMIT_FLAG}); every -Z pass "
        f"reads past an agreement AccurateRip rejects ({_until.REREAD_UNTIL_ACCURATERIP_FLAG}"
        f" {_until.REREAD_ACCURATERIP_CONFIDENCE}), where the build takes each."
    )
    lines.append(
        f"{PLAN_PREFIX}   Who drove the rip (--consumer {backend.consumer_tag()}): "
        "sent where the build supports it; cyanrip logs it as unverified."
    )
    # `-r` is two limits, and the second is the one that decides whether the
    # secure re-read above can succeed: it caps the whole-track reads a `-Z`
    # track may take. Said here with the arithmetic, because "-r: 3" beside
    # "-Z 2" reads as generous and leaves no room for one read that disagrees.
    retries = retries_flag_value(max_retries)
    ceiling = (
        f"{retries}"
        if retries is not None
        else f"not sent (setting 0), so cyanrip's own default of {DEFAULT_MAX_RETRIES}"
    )
    lines.append(
        f"{PLAN_PREFIX}   Retry ceiling (-r): {ceiling} — per unreadable frame, "
        "and the most whole-track reads a secure re-read may take."
    )
    if mode != MODE_OFF:
        reads = whole_track_reads_allowed(retries)
        spare = reads - (secure_rerip_matches + 1)
        lines.append(
            f"{PLAN_PREFIX}   → A re-read track may be read up to {reads} times to "
            f"find {secure_rerip_matches + 1} identical reads: room for "
            f"{max(spare, 0)} read(s) that disagree"
            + (
                "."
                if spare >= 0
                else " — it can NEVER succeed, so the argv check refuses it."
            )
        )
    lines.append(
        f"{PLAN_PREFIX}   Cover art (-G suppresses it): "
        + (f"{cover_art}" if cover_art else "not fetched (-G sent)")
    )
    lines.append(f"{PLAN_PREFIX}   Output (-o): {output_format}")
    if only_tracks:
        total = f" of {disc_track_total}" if disc_track_total else ""
        lines.append(
            f"{PLAN_PREFIX}   Tracks (-l): only "
            f"{', '.join(str(n) for n in only_tracks)}{total} — the rest of the "
            "disc is NOT read."
        )
    else:
        total = f" ({disc_track_total} on the TOC)" if disc_track_total else ""
        lines.append(f"{PLAN_PREFIX}   Tracks (-l): whole disc{total}")

    # --- Two things stated outright, because "it isn't in the plan" and "the plan
    # forgot it" look identical to a reader: the lookup that is always disabled,
    # and the diagnostics record that is always asked for.
    lines.append(
        f"{PLAN_PREFIX}   MusicBrainz lookup (-N): ALWAYS disabled — Platterpus "
        "supplies the tags it already fetched (Critical rule #5)."
    )
    # **THIS LINE DENIED A FLAG THE ARGV CARRIES, 8 TIMES IN ONE RIG RUN.**
    # Reported by the cyanrip fork, round-16 lap 4 §H1, counted rather than
    # sampled: 16 `[plan]` claims in the 2026-09-07 app log, and the 8 from
    # 2026-09-06 23:07 onward are each followed 250-280 ms later by a
    # `rip starting:` argv ending `-G -j cyanrip-diagnostics.json`. The 8 from
    # 2026-09-05 were truthful — `-j` joined the builder on 2026-09-05 and this
    # sentence was not revisited.
    #
    # It matters because this block's whole stated purpose is to be compared
    # against the ripper's own `Invoked as:`, so a reader doing exactly what it
    # asks finds a denial and the flag. Same shape as our own §0b.1: a true
    # sentence that a later change made false, in a surface whose job is
    # agreement.
    #
    # `--cache-probe` (`-x` until `.23`) is still never sent — that half was and is
    # correct — so the two are split, which is what let one of them go stale.
    # "Beside the rip's output" was the wish, not the fact: cyanrip writes it in
    # the rips folder, and it stays there (`diagnostics_record`). The sentence
    # now says where it is and how it reaches a report bundle.
    lines.append(
        f"{PLAN_PREFIX}   Diagnostics ({DIAGNOSTICS_FLAG}, formerly -j): ALWAYS "
        "sent — every rip asks for a "
        f"machine-readable record ({backend.DIAGNOSTICS_RECORD_PREFIX}-<stamp>.json). "
        "cyanrip writes it in the rips folder, not the album folder, and this "
        "rip's report bundle collects it from there."
    )
    lines.append(
        f"{PLAN_PREFIX}   Cache probe (--cache-probe): NEVER sent by a rip. Not part of our "
        "argv surface; run it directly against the ripper (Tools → Run tests…, "
        "or the rig-session harness) if you need that measurement."
    )
    return lines
