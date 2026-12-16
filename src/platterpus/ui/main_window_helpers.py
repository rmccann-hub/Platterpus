"""Pure helper functions for the main window.

These are deliberately free functions, not methods: they take plain
inputs and return plain outputs with no dependence on the window's
widgets or Qt state, which makes them trivially unit-testable and keeps
``main_window.py`` focused on wiring. Extracted from ``main_window`` as
part of the 2026-06-13 modularization (the window had grown into a
1700-line god-object); ``main_window`` re-exports these names so existing
imports keep working.

Future contributors: any new "transform a string / summarize a parsed
object" logic for the main window belongs here, not as a method on
``MainWindow``. If a helper starts needing widget state, that's a sign it
should be a method instead.
"""

from __future__ import annotations

import logging
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

from platterpus import diagnostics, naming, written_whole
from platterpus.adapters import cyanrip_backend
from platterpus.adapters.rip_backend import RipMetadata
from platterpus.data_tracks import audio_track_totals, is_data_track
from platterpus.finish_wording import LIVE_LOG_TAB, finished_line, tracks_phrase
from platterpus.parsers.rip_log import track_accuraterip_verified
from platterpus.replaced_read_errors import ErrorsInReplacedReads
from platterpus.rip_health import (
    error_lines_contradicting_summary,
    health_reads_clean,
)
from platterpus.track_proof import contradicted_tracks_sentence
from platterpus.unreadable_words import status_clause as unreadable_clause
from platterpus.verdict import (
    accuraterip_contradictions,
    track_accuraterip_contradiction,
    track_has_unverified_skips,
)

log = logging.getLogger(__name__)

#: The one title of every "no drive is selected" message (Set up drive, a read
#: offset saved with no drive, Rip as Unknown Album). It had three, "Set up
#: drive", "Select a drive first" and "Cannot rip", for the same situation
#: (screen audit of 2026-12-04, TASKS R264). The title says what is wrong; the
#: message says what to do.
NO_DRIVE_TITLE: str = "No drive selected"

# Audio extensions that mark a folder as already holding a rip (mirrors the
# Critical-Rule-#8 media list + .githooks/pre-commit). Used to detect an
# occupied album folder so an unknown-disc rip never silently overwrites a
# previous disc's archival master.
_AUDIO_EXTS: frozenset[str] = frozenset(
    {
        ".flac", ".wav", ".mp3", ".m4a", ".aac", ".ogg", ".oga", ".opus",
        ".wv", ".ape", ".wma", ".aiff", ".aif", ".alac", ".dsf", ".dff",
    }
)  # fmt: skip

# A single path component may be at most NAME_MAX bytes on every mainstream
# Linux filesystem (ext4/btrfs/xfs) — 255 *bytes*, not characters. A long CJK or
# accented title is multi-byte in UTF-8 (≈3 bytes/CJK char), so ~85 characters
# already blows the limit and directory creation would fail. We cap here.
_NAME_MAX_BYTES: int = naming.NAME_MAX_BYTES  # one limit, shared with the R88 check


def _dir_has_audio(directory: Path) -> bool:
    """True if ``directory`` already contains at least one audio file.

    Best-effort and never raises — a missing/unreadable directory reads as
    "no audio" so the caller proceeds normally.
    """
    try:
        return any(
            p.is_file() and p.suffix.lower() in _AUDIO_EXTS for p in directory.iterdir()
        )
    except OSError:
        return False


def unique_album_title(
    output_root: Path, artist: str, title: str, *, max_tries: int = 999
) -> str:
    """Return an album title whose folder isn't already holding a rip.

    An unknown-disc rip names its folder literally from what the user typed
    (``output_root/artist/title``). Two *different* unknown discs both left at the
    defaults ("Unknown Artist" / "Unknown Album") would otherwise land in the SAME
    folder and the second rip would silently overwrite the first — destroying an
    archival master (the never-touch-the-user's-music line). This returns:

    * ``title`` unchanged when the target folder is absent or has no audio, or
    * the first free ``"title (2)"``, ``"title (3)"``… whose folder holds no audio.

    Pure + filesystem-only (no Qt); never raises — on any error it returns the
    original title so the rip proceeds exactly as before. (Known/identified discs
    are deliberately NOT auto-suffixed: re-ripping the same album to the same
    folder is usually intentional, so that case is left for a future confirm.)
    """
    try:
        if not _dir_has_audio(output_root / artist / title):
            return title
        for n in range(2, max_tries + 1):
            candidate = f"{title} ({n})"
            if not _dir_has_audio(output_root / artist / candidate):
                return candidate
        return title
    except OSError:
        return title


# A substituted character is replaced one-for-one, so a real rendering and our
# prediction differ only at substitution points. `unicode` modes write look-alike
# glyphs (all non-ASCII); `simple` modes write `_` (P7b), and `'` for `"`, which is
# left out: we pin `unicode`, which never writes it, so it could only add a spurious
# second candidate, and two withdraw Replace from the prompt. Narrow, so a near-title
# never matches.
_SUBSTITUTION_TARGETS_ASCII: frozenset[str] = frozenset({"_", "-", " "})


def _is_sanitised_rendering_of(predicted: str, actual: str) -> bool:
    """True if ``actual`` could be cyanrip's rendering of ``predicted``.

    Equal strings qualify. Otherwise every differing position must be one where
    a substitution could plausibly have happened: our character is one a
    portable sanitiser replaces (:data:`naming.SUBSTITUTION_SOURCES`) *and*
    theirs looks like a stand-in rather than a different word.

    Deliberately asymmetric — the constraint is on OUR character, not just
    theirs. A rule that only asked "are both sides odd characters" would match
    "Café" against "Cafè", two genuinely different titles.
    """
    if predicted == actual:
        return True
    if len(predicted) != len(actual):
        return False  # substitution is one-for-one; a length change is a different name
    # strict=True is free here — the length check above already guarantees it —
    # and it keeps the guarantee stated where a future edit would break it.
    for ours, theirs in zip(predicted, actual, strict=True):
        if ours == theirs:
            continue
        if ours not in naming.SUBSTITUTION_SOURCES:
            return False
        if theirs.isascii() and theirs not in _SUBSTITUTION_TARGETS_ASCII:
            return False
    return True


def _sanitised_siblings(parent: Path, name: str) -> tuple[Path, ...]:
    """Every folder in ``parent`` that could be a sanitised rendering of ``name``.

    Sorted by name, so the order is the same on every run. Empty when nothing
    matches or on any OS error. Folders only: the caller names these in a prompt
    as places the rip could land, and a file cannot be one.

    **Two matches are an answer, not a refusal** (maintainer ruling, 2026-09-27).
    This used to return nothing on a tie ("refuse rather than guess"), so the guard
    probed a folder that did not exist, found no audio and asked nothing: the
    2026-08-23 silent overwrite by a second route. For a `"` the tie is real, not
    contrived: cyanrip writes `“` or `”` by a parity flag no table can predict
    (P7d), so `a“b` and `a”b` are both this album's and either may be overwritten.
    """
    try:
        return tuple(
            sorted(
                (
                    child
                    for child in parent.iterdir()
                    if _is_sanitised_rendering_of(name, child.name) and child.is_dir()
                ),
                key=lambda child: child.name,
            )
        )
    except OSError:
        return ()


def resolve_sanitised_paths(output_root: Path, relative: Path) -> tuple[Path, ...]:
    """Map a *predicted* rip path onto every folder on disk it could be.

    **Why this exists.** cyanrip renders the naming template itself and swaps
    path-problematic characters in tag values for stand-ins. We predict that
    rendering (:mod:`platterpus.naming`) so the overwrite guard can look before
    a rip starts — and on 2026-08-23 the prediction missed by one character
    (`<` → `‹`, a mapping no table on our side knew about). The guard therefore
    probed a folder that did not exist, found no audio, asked nothing, and a
    completed 14-track archival rip was overwritten by a 2-track one.

    The old code documented that risk and called it fail-safe: *"it can only
    ever miss a collision, never invent one (fail-safe toward not blocking the
    user)"*. **That reasoning is inverted.** Missing the collision IS the
    destructive outcome; inventing one costs a dialog. "Fail-safe" had been
    defined as "never interrupt", for a guard whose whole job is to interrupt
    before the user's music is destroyed.

    So we stop needing the table to be right. Walk the predicted path segment by
    segment; take EVERY on-disk child that could be a sanitised rendering of it,
    the literal name included when that exists, otherwise the literal name
    (nothing is there — which is the correct answer for a first rip).

    **An existing literal does not end the search** (review R3, 2026-09-28). It
    used to: the literal child was taken whenever it existed and its look-alikes
    were never read. For a title with a `"` the literal is a name cyanrip never
    writes (it writes `“` or `”`, P7d), yet a folder can still carry it — an
    unknown-disc rip keeps the `"` as typed. So an empty `a"b` hid a full `a“b`,
    the guard asked nothing, and the rip wrote into `a“b`.

    **Several siblings branch the walk; they do not end it.** Each is followed on
    to the next segment, so a tie at the artist folder still finds the album
    folder under each artist. The result is therefore never empty: one path in
    the ordinary case, and more than one exactly when the disk holds several
    folders the rip could land in — which the overwrite prompt must name, since
    none of them can be told apart from here. It is bounded by what is on disk:
    every extra path is an existing folder, or the literal under one.

    Pure filesystem reads, no Qt: an unreadable folder degrades to the literal
    prediction, i.e. exactly the old behaviour.
    """
    branches: list[Path] = [output_root]
    for segment in relative.parts:
        extended: list[Path] = []
        for current in branches:
            # `_is_sanitised_rendering_of` accepts equal names, so an existing
            # literal folder is one of the matches rather than a reason to stop.
            extended.extend(
                _sanitised_siblings(current, segment) or (current / segment,)
            )
        branches = extended
    # Each branch has its own parent, so no path repeats; dict.fromkeys keeps the
    # walk's order while making that a guarantee rather than an argument.
    return tuple(dict.fromkeys(branches))


def known_album_folders(
    output_root: Path, track_template: str, metadata: RipMetadata
) -> tuple[Path, ...]:
    """Every folder a KNOWN (identified) disc's rip could write into.

    Unlike an unknown disc — whose folder we build literally — a known disc's
    folder is produced by cyanrip rendering the ``-D`` scheme from the tags we
    hand it. That ``-D`` comes from the function the argv builder uses
    (:func:`cyanrip_backend.album_folder_scheme`, rendered by
    :func:`cyanrip_backend.predicted_album_folder`), fed the SAME metadata the rip
    is fed, disc position included, so the caller can check whether that folder
    already holds a rip *before* starting.

    **One computation, two callers, since 2026-09-28.** This rendered the DISC
    template with a sample track that was always disc 1 of 1. cyanrip never sees
    the disc template (the backend builds ``-D`` from the TRACK template), so a
    custom track template whose folder differed was never checked; and a ``%N``
    folder on disc 2 of a set was predicted as disc 1's. Either way a finished
    rip could be overwritten without a prompt.

    The rendered prediction is then resolved against what is actually on disk
    (:func:`resolve_sanitised_paths`), so a character cyanrip maps differently
    from our table still finds the real folder. Before that it did not: the
    prediction missed by one glyph, the overwrite prompt never fired, and a
    14-track archival rip was overwritten without a word (2026-08-23). The
    docstring here used to argue that a miss was the safe direction; it is the
    destructive one.

    **Plural since 2026-09-27**, because the disk can hold more than one folder
    this album could be (`a“b` and `a”b` for a title `a"b`). It returned one path
    then, and on such a tie it returned the literal prediction, a folder that did
    not exist, so the prompt stood down. A caller must look at every path here.

    When nothing on disk matches, the literal prediction comes back alone, which
    is the right answer for an album that has not been ripped yet. Never empty: a
    track template with no folder part rips into cyanrip's default folder, which is
    predicted too (``cyanrip_backend.DEFAULT_FOLDER_FOR_OUR_RIP``). Some paths here
    may not exist; the caller decides on the ones that do.
    """
    folder = cyanrip_backend.predicted_album_folder(track_template, metadata)
    return resolve_sanitised_paths(output_root, Path(folder))


def suffix_album_folder_template(template: str, n: int) -> str:
    """Append ``" (n)"`` to the album-folder segment of a naming template.

    The album folder is the directory immediately containing the track files —
    the second-to-last ``/``-separated segment (the last segment is the base
    filename). We suffix *that* segment only, so the tag tokens (``%d`` etc.)
    stay intact and the FLAC's album tag is unchanged — only the on-disk folder
    gets a ``(2)``. E.g. ``"%A/%d/%t - %n"`` → ``"%A/%d (2)/%t - %n"``.

    A single-segment template has no folder of its own: its rip lands in
    cyanrip's default ``<album> [FLAC]``, so the numbered folder is that one,
    written out (``%d [FLAC] (2)/%t - %n``). It was returned unchanged, so "Rip to
    a new folder" found no free folder and fell back to the occupied one.
    """
    parts = template.split("/")
    if len(parts) < 2:
        return f"%d [FLAC] ({n})/{template}"
    folder_idx = len(parts) - 2
    parts[folder_idx] = f"{parts[folder_idx]} ({n})"
    return "/".join(parts)


def free_album_folder_templates(
    output_root: Path,
    disc_template: str,
    track_template: str,
    metadata: RipMetadata,
    *,
    max_tries: int = 999,
) -> tuple[str, str]:
    """Suffixed (disc_template, track_template) whose album folder is free.

    Used for the "rip to a new folder" choice when a known-disc rip would land
    on a folder that already holds audio: finds the smallest ``(2)``, ``(3)``…
    whose rendered folder has no audio and returns both templates suffixed the
    same way (so the track files and the disc log/cue land together). Falls back
    to the originals if none is free within ``max_tries`` (never raises).

    The folder tested is the suffixed TRACK template's, because that is the one
    cyanrip writes (see :func:`known_album_folders`); the disc template is
    suffixed alongside so the pair stays a pair.

    A suffix is free only when EVERY folder it could resolve to is free: with
    `a“b (2)` empty and `a”b (2)` full, cyanrip may pick either, so (2) is taken.
    """
    try:
        for n in range(2, max_tries + 1):
            candidate_track = suffix_album_folder_template(track_template, n)
            folders = known_album_folders(output_root, candidate_track, metadata)
            if not any(_dir_has_audio(folder) for folder in folders):
                return (
                    suffix_album_folder_template(disc_template, n),
                    candidate_track,
                )
    except OSError as exc:
        # NEVER SILENT. This was a bare `pass`, and the consequence is not cosmetic:
        # falling back to the ORIGINAL templates means the rip lands in the folder
        # the user chose "rip to a new folder" specifically to avoid, and could
        # overwrite audio already there. Failing quietly turned a permissions
        # problem into an apparent product decision.
        log.warning(
            "could not find a free album folder under %s (%s) — falling back to the "
            "ORIGINAL templates, so this rip may land in a folder that already "
            "holds audio",
            output_root,
            exc,
        )
        diagnostics.warning(
            "library.move_failed",
            "could not probe for a free album folder, so this rip uses the original "
            "folder name — it may write into a folder that already contains audio",
            detail=f"{output_root}: {exc}",
            where="ui.main_window_helpers.free_album_folder_templates",
        )
    return (disc_template, track_template)


def ambiguous_overwrite_text(
    candidates: tuple[Path, ...], occupied: frozenset[Path]
) -> str:
    """The overwrite prompt's wording when more than one folder could be the target.

    Names EVERY candidate, each marked with whether it already holds a rip, so the
    user sees there is more than one and which of them this rip could overwrite.
    The names come from MusicBrainz tags, so the box showing this must be
    PlainText (Critical rule #12); nothing here is markup.
    """
    lines = [
        f"This album could be ripped into any of these {len(candidates)} folders. "
        "Their names differ only where cyanrip swaps a character for a look-alike, "
        "so Platterpus cannot tell which one it will write into:",
        "",
    ]
    lines += [
        f"• {folder} — {'⚠ already holds a rip' if folder in occupied else 'no rip'}"
        for folder in candidates
    ]
    lines += [
        "",
        "Ripping into a folder that holds a rip overwrites its files."
        if occupied
        else "Neither holds a rip yet, but this rip would land in one of them "
        "with no way to choose which.",
    ]
    return "\n".join(lines)


def safe_path_segment(value: str) -> str:
    """Make a user string safe to drop literally into a rip-naming template.

    Used per path component for the unknown-album path (built from what the user
    typed), so it must be robust across locales and to odd/corrupt tag values:

    * strips whitespace, turns ``/`` into ``-`` (it'd create stray subdirs), and
      drops ``%`` (the ripper treats it as a format code);
    * strips NUL, C0 control characters and lone surrogates (never valid in a
      path — a corrupt or adversarial tag could carry them);
    * refuses ``.``/``..`` (the filesystem's current/parent-dir names) by
      returning ``""`` — so a disc literally titled ``..`` can't create a no-op
      or traversing directory;
    * caps the result at 255 UTF-8 **bytes** (the filesystem NAME_MAX), truncating
      on a codepoint boundary so a very long international title still yields a
      creatable folder rather than an mkdir failure.

    Returns ``""`` for blank/degenerate input so callers fall back to an
    "Unknown …" placeholder.
    """
    cleaned = (value or "").strip().replace("/", "-").replace("%", "")
    # Drop NUL + C0 controls (< space), DEL and lone surrogates (no UTF-8 name can
    # hold one; the encode below raised on it); re-strip for exposed whitespace.
    cleaned = "".join(
        ch
        for ch in cleaned
        if ch >= " " and ch != "\x7f" and not "\ud800" <= ch <= "\udfff"
    ).strip()
    # Cap at NAME_MAX bytes on a codepoint boundary (errors="ignore" drops a
    # partial trailing multi-byte char left by the byte-slice).
    encoded = cleaned.encode("utf-8")
    if len(encoded) > _NAME_MAX_BYTES:
        cleaned = encoded[:_NAME_MAX_BYTES].decode("utf-8", "ignore").strip()
    # "." and ".." are filesystem-special — never let a title become one. AFTER
    # the cap, because the cap strips what it cuts to: ".." + 253 spaces + "x"
    # used to come back as "..".
    if cleaned in (".", ".."):
        return ""
    return cleaned


def friendly_disc_scan_error(error_text: str) -> str:
    """Turn known disc-scan failures into plain language with a next step.

    The headline case (real-user report, 2026-06-10, on the ripper older
    versions used): it had cdrdao read the disc's table of contents into a
    temp file; when the drive isn't ready yet (disc still spinning up, or
    scanned the instant it was inserted) cdrdao produces nothing and the
    ripper tripped over the missing file — a ``FileNotFoundError`` naming
    its ``….cdrdao.read-toc.….task`` temp file. A retry almost always
    succeeds, so point at the Rescan disc button instead of showing a raw
    traceback line.

    Future contributors: add new ``if <signature>: return <plain message>``
    branches here as real-user reports surface other recoverable scan
    failures. Always fall through to the raw text for anything unrecognized
    — never hide information the user might need to report a bug.
    """
    if "read-toc" in error_text and (
        "FileNotFoundError" in error_text or "No such file" in error_text
    ):
        return (
            "The drive couldn't read the disc's table of contents — this "
            "usually means the disc wasn't ready yet (still spinning up). "
            "Click “Rescan disc” to try again."
        )
    # Cold-container start (real-user report, 2026-06-27): the FIRST ripper
    # call of a session has to start the Distrobox container, which can take
    # longer than the timeout. The timeouts were raised to budget for it, but
    # if one is still hit a retry runs against the now-warm container and
    # almost always succeeds — so point at Rescan rather than the raw text.
    if "timed out" in error_text:
        return (
            "Reading the disc took too long — the first scan after opening "
            "the app has to start the ripping container, which can be slow. "
            "Click “Rescan disc” to try again (it’s much faster the second time)."
        )
    return error_text


def fidelity_summary(
    rip_log: object,
    *,
    expected_track_total: int | None = None,
    cancelled: bool = False,
    replaced_reads: ErrorsInReplacedReads | None = None,
    verdict_level: str | None = None,
    repaired: Collection[object] = (),
    unreadable: Collection[int] = (),
) -> str:
    """One-line rip-quality verdict for the status label.

    ``unreadable`` is the tracks ``unreadable_track.unreadable_tracks`` found
    unreadable on this drive (TASKS R49); they are named right after the tally,
    as the one thing on the line a person must act on, never as clean.

    ``repaired`` is the tracks a CTDB repair replaced AND a fresh CTDB check
    confirmed: ``reconciled_verdict.repaired_tracks``'s confirmed ones, the one
    source the reconciled verdict line reads. Such a track is not listed as
    needing attention or as WRONG (the line under the banner says CTDB decides
    it); the line says it was repaired and that AccurateRip rejected the read it
    replaced. Empty (the default, and every rip before the repair lands) changes
    nothing.

    ``verdict_level`` is the verdict banner's level as the window shows it
    (``RipProgress.verdict_level()``), so the line's first words carry the same
    mark as the banner beside it: ``✓ Finished`` only over a verified rip,
    ``⚠ Finished — 2 tracks need attention`` over one AccurateRip contradicts
    (UX review V1, 2026-11-17: the line read "Done" over an amber banner). The
    lead is worded by :func:`platterpus.finish_wording.finished_line`; nothing
    here decides the verdict. None (the default) means no verdict is known, and
    the lead then carries no pass mark.

    ``expected_track_total`` is how many tracks the rip was ASKED to produce
    (:func:`platterpus.verdict.expected_track_total` — the disc's count, or the
    user's Rip? selection when they chose a subset). Keyword-only and defaulted so
    every existing caller and test keeps working; supplying it is what stops this
    line disagreeing with the trust banner beside it about how complete the rip is.

    ``cancelled`` is set when the user cancelled after the album pass finished
    (the rip still counts as produced, so this runs): the line then says so
    instead of opening with "Done". On the 2026-10-04 rig run a cancel during
    the securing pass read "Done — all 18 tracks ripped cleanly" while the
    report beside it said ``cancelled``.

    A legacy-format log records a Test CRC and a Copy CRC per track (the
    ripper that wrote it read each track twice); a match means the two
    independent reads were bit-identical (a secure, archival-quality rip).
    A cyanrip log is worded around what cyanrip checks instead (below).
    This surfaces that confidence directly so the user doesn't have to open
    the log to confirm fidelity — addressing the
    "I can't confirm fidelity" feedback. AccurateRip is reported only when
    it actually matched, since it's "not in database" for any disc nobody
    has submitted (e.g. CD-Rs).

    Takes ``object`` and reads fields via ``getattr`` defensively because it
    must accept both the cyanrip and legacy-format ``RipLog`` shapes (and never
    raise on a partially-parsed log). Future contributors adding a third
    backend: give its log a ``log_creator`` prefix and branch on it here,
    wording the verdict around what that ripper actually verifies — don't
    claim a Test/Copy match a ripper didn't perform.
    """
    every_track = getattr(rip_log, "tracks", ()) or ()
    # `expected_track_total` is the number of tracks this rip was ASKED for; the
    # log only contains the ones it got to. Using the log's own count made a
    # cancelled 2-of-14 rip announce "all 2 tracks ripped cleanly" — the same
    # wrong-denominator bug the trust banner had, on the surface that also feeds
    # the desktop notification. The banner was given this fact and this function
    # was not, six lines apart, which is how a fix reaches three surfaces out of
    # four (audit finding, 2026-07-30).
    #
    # AUDIO tracks, with the banner's own key (TASKS R13). The total counts an
    # Enhanced CD's data track and a data track is never "ripped successfully", so
    # a mixed disc whose audio was flawless read "2/3 tracks ripped cleanly".
    # `audio_track_totals` takes each logged data track out of both sides.
    tracks = [t for t in every_track if not is_data_track(t)]
    total, _logged = audio_track_totals(rip_log, expected_track_total)
    # No audio track logged (none, or a disc of data only): nothing to grade.
    if not tracks:
        return "Rip cancelled." if cancelled else "Finished."

    # A track AccurateRip contradicts is never counted clean, by the one predicate
    # the EAC-layout log's `Proof:` row, the report and the results table ask
    # (TASKS R112: the 2026-11-03 Full acceptance run's line said "all 14 tracks ripped
    # cleanly" over track 5, which only matched frame 450).
    kinds = [(t, track_accuraterip_contradiction(t)) for t in tracks]
    contradicted = {id(t) for t, kind in kinds if kind}
    # A track a confirmed CTDB repair replaced is no longer the read AccurateRip
    # rejected: named as repaired, never as WRONG or as needing attention (R181,
    # the reconciled line's own source). It still does not count as ripped clean.
    replaced = set(repaired)
    contradictions = [
        (n, kind)
        for n, kind in accuraterip_contradictions(rip_log)
        if n not in replaced
    ]
    wrong = contradicted_tracks_sentence(contradictions)
    fixed = sorted(
        n
        for n in replaced
        if any(getattr(t, "number", None) == n for t in tracks) and isinstance(n, int)
    )
    repaired_clause = (
        f" {tracks_phrase(fixed).capitalize()} "
        f"{'were' if len(fixed) > 1 else 'was'} repaired from CTDB and a fresh CTDB "
        f"check verifies {'them' if len(fixed) > 1 else 'it'}; AccurateRip rejected "
        "the read it replaced."
        if fixed
        else ""
    )
    # The same tracks, by number, for the line's lead ("2 tracks need attention").
    attention = [number for number, _kind in contradictions]
    # The one-frame note names a subset of these tracks more softly ("the rest
    # unverified"), so it gives way to the sentence that says WRONG.
    partial = "" if wrong else _partial_accurate_clause(rip_log)

    # Counted in English for a one-track rip (TASKS R113: "all 1 tracks").
    all_n = f"all {total} tracks" if total > 1 else "1 of 1 track"
    noun = "tracks" if total > 1 else "track"

    def lead(body: str, *, clean: bool) -> str:
        """The whole line: the lead, then ``body`` (which carries every clause).

        Applied once, to the finished body, so a clause appended after the
        tally (a file not written whole) is under the same lead and counts
        against ``clean``.
        """
        if cancelled:
            return (
                "Rip cancelled after the read finished; what runs after it was "
                f"stopped. {body[:1].upper()}{body[1:]}"
            )
        return finished_line(
            body, verdict_level=verdict_level, body_clean=clean, attention=attention
        )

    # cyanrip's verification model differs from the legacy format's: one EAC
    # CRC per track plus a paranoia error count, not a test+copy dual read.
    # Word the verdict to match what was actually checked.
    if str(getattr(rip_log, "log_creator", "")).startswith("cyanrip"):
        # A track whose reads paranoia could not all verify, and that AccurateRip
        # did not confirm, is not "clean" whatever the ripper's error count says
        # (`track_has_unverified_skips`; track 18 of the 2026-10-04 rig run).
        skipped = [t for t in tracks if track_has_unverified_skips(t)]
        clean = sum(
            1
            for t in tracks
            if getattr(t, "status", "") == "ripped successfully"
            and t not in skipped
            and id(t) not in contradicted
        )
        # Health by the one function the report also asks (`rip_health`), so an
        # error line under "Ripping errors: 0", or errors only in a replaced read
        # (TASKS R59), cannot read one way here and another in the report.
        no_errors = health_reads_clean(rip_log, replaced_reads)
        contradicting = error_lines_contradicting_summary(rip_log)
        tally_clean = clean == total and no_errors
        if tally_clean:
            summary = f"{all_n} ripped cleanly, no read errors."
        elif contradicting:
            summary = (
                f"{clean}/{total} {noun} ripped, but the ripper printed an error its "
                f"own count of 0 errors leaves out: “{contradicting[0].strip()}”. "
                f"See the {LIVE_LOG_TAB} tab." + (f" ⚠ {wrong}." if wrong else "")
            )
        elif wrong:
            # The paranoia note is a second fact, kept even for a track named above.
            listed = ", ".join(str(getattr(t, "number", "?")) for t in skipped)
            also = (
                f" On track(s) {listed} the ripper could not verify every read."
                if skipped
                else ""
            )
            summary = (
                f"{clean}/{total} {noun} ripped cleanly. ⚠ {wrong}.{also} "
                f"See the {LIVE_LOG_TAB} tab."
            )
        elif skipped:
            listed = ", ".join(str(getattr(t, "number", "?")) for t in skipped)
            summary = (
                f"{clean}/{total} {noun} ripped cleanly; on track(s) {listed} the "
                "ripper could not verify every read and AccurateRip did not confirm "
                f"the audio. See the {LIVE_LOG_TAB} tab."
            )
        else:
            summary = (
                f"{clean}/{total} {noun} ripped cleanly; "
                # Name the TAB, not "the log". This means the rip's own log, which is
                # on screen right now behind a button — naming the place beats naming
                # a file the user would have to go find.
                f"see the {LIVE_LOG_TAB} tab for the rest."
            )
        clause = _accuraterip_clause(rip_log)
        if clause is None:  # no per-track AR data → legacy summary-string fallback
            ar = getattr(rip_log, "accuraterip_summary", "") or ""
            clause = f" AccurateRip: {ar}." if ar and not ar.startswith("0/") else ""
        # Which files the ripper says are damaged (`.27`'s `not written whole:`),
        # named right after the tally: the one thing on this line the user must
        # act on, and the log is the only other place it is said.
        damaged = written_whole.status_clause(rip_log)
        unreadable_said = unreadable_clause(set(unreadable) - replaced)
        return lead(
            summary + unreadable_said + repaired_clause + damaged + clause + partial,
            clean=tally_clean and not damaged and not partial and not unreadable_said,
        )
    verified = sum(
        1
        for t in tracks
        if getattr(t, "test_crc", "")
        and getattr(t, "test_crc", "") == getattr(t, "copy_crc", "")
    )
    if wrong:
        summary = f"{verified}/{total} {noun} read alike twice. ⚠ {wrong}."
    elif verified == total:
        summary = f"{all_n} read consistently, Test/Copy CRCs match."
    else:
        summary = (
            f"{verified}/{total} {noun} CRC-verified; see the {LIVE_LOG_TAB} tab for the "
            "rest."
        )
    clause = _accuraterip_clause(rip_log)
    if clause is None:  # no per-track AR data → legacy summary-string fallback
        ar = (getattr(rip_log, "accuraterip_summary", "") or "").lower()
        clause = (
            " AccurateRip confirmed." if "exact match" in ar or "found" in ar else ""
        )
    return lead(
        summary + repaired_clause + clause + partial,
        clean=verified == total and not wrong and not partial,
    )


@dataclass(frozen=True)
class FinishedLine:
    """What the finished rip's status line was built from, and what it showed.

    Kept by the window so the line can be built again when a CTDB repair lands
    (`fidelity_summary`'s ``repaired``), and only while it is still the line on
    screen: ``shown`` is the text as set, so a later status (a read-stability
    summary, a disc-identity warning) is never overwritten by a stale rebuild.
    """

    rip_log: object
    expected_track_total: int | None
    cancelled: bool
    replaced_reads: ErrorsInReplacedReads | None
    suffix: str
    shown: str
    #: The tracks unreadable on this drive at the finish (TASKS R49), so a
    #: rebuild names them less any a confirmed repair has since replaced.
    unreadable: tuple[int, ...] = ()


def _partial_accurate_clause(rip_log: object) -> str:
    """A short note when on some tracks only one frame matched AccurateRip.

    cyanrip reports these as "partially accurately ripped" up to +platterpus.16,
    and as "one frame only" from .17. This docstring used to
    say the audio was "almost certainly correct (it matches AccurateRip at the
    common pressing offset)", and on 2026-09-24 one such track held wrong audio:
    one frame matching verifies one frame (see :mod:`platterpus.one_frame_match`).
    So the note says what matched and that the rest is unverified, which is also
    why "12/14 verified" is not "14/14". Empty when there were none (the common
    case). Never raises.

    Uses the shared :func:`~platterpus.verdict.track_accuraterip_partial`, which
    requires an actual *match* at the variant offset. Counting the mere presence
    of the "Accurip 450:" line (as this did) reported a partial for a track whose
    variant lookup said "not found" (audit finding, 2026-07-28).
    """
    from platterpus.verdict import track_accuraterip_partial

    count = 0
    for track in getattr(rip_log, "tracks", ()) or ():
        if track_accuraterip_partial(track):
            count += 1
    if count == 0:
        return ""
    noun = "track" if count == 1 else "tracks"
    return (
        f" On {count} {noun}, only one frame matched AccurateRip (the rest unverified)."
    )


def _accuraterip_clause(rip_log: object) -> str | None:
    """The ' AccurateRip: …' suffix for the status line, from per-track data.

    Counts verified tracks with the SAME rule the results-pane verdict banner
    uses (:func:`track_accuraterip_verified`, confidence ≥ 1), so the status
    line and the banner can never disagree about how many tracks AccurateRip
    confirmed. Returns:

    * ``None`` — no per-track AccurateRip data was parsed; the caller should
      fall back to the legacy ``accuraterip_summary`` string heuristic.
    * ``""`` — AR data exists but nothing matched (we never append a
      non-confirmation).
    * ``" AccurateRip: …"`` — the verified count, worded like the banner.
    """
    # Audio tracks only, as the banner counts them (TASKS R13): a data track has
    # no AccurateRip result, so with it in `total` a mixed disc whose every audio
    # track verified read "AccurateRip: 2/3 verified".
    tracks = [t for t in getattr(rip_log, "tracks", ()) or () if not is_data_track(t)]
    has_ar = any(
        getattr(t, "accuraterip_v1", None) is not None
        or getattr(t, "accuraterip_v2", None) is not None
        for t in tracks
    )
    if not has_ar:
        return None
    total = len(tracks)
    verified = sum(1 for t in tracks if track_accuraterip_verified(t))
    if verified == 0:
        return ""
    if verified == total:
        return f" AccurateRip: {'all' if total > 1 else '1 of'} {total} verified."
    return f" AccurateRip: {verified}/{total} verified."
